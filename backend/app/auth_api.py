"""Staff sign-in and account management endpoints. Mounted for production only (the demo sandbox has no accounts)."""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .api import ADMIN, SESSION_COOKIE, current_user
from .clientip import client_ip
from .context import current
from .users import AuthError, User

auth_router = APIRouter()
admin_router = APIRouter()

_ERROR_STATUS = {"invalid_credentials": 401, "mfa_required": 401, "bad_password": 400, "weak_password": 422, "invalid": 422,
                 "bad_code": 400, "not_found": 404, "conflict": 409, "forbidden": 403}


def _raise(exc: AuthError):
    status = _ERROR_STATUS.get(exc.code, 400)
    detail = {"reason": exc.code}
    if exc.message:
        detail["message"] = exc.message
    raise HTTPException(status, detail)


def _client_ip(request: Request) -> str:
    return client_ip(request)  # not the first X-Forwarded-For value: a caller can write that one (see clientip.py)


def _set_cookie(response: Response, token: str) -> None:
    cfg = current().config
    response.set_cookie(SESSION_COOKIE, token, max_age=int(cfg.session_hours * 3600), httponly=True, secure=cfg.cookie_secure,
                        samesite="lax", path="/")


def _me(user: User) -> Dict[str, Any]:
    ctx = current()
    return {"user": user.public(), "demo": False,
            "mfa_setup_required": bool(ctx.auth.mfa_required_for(user) and not user.totp_enabled) if ctx.auth else False}


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=500)
    otp: Optional[str] = Field(default=None, max_length=12)


@auth_router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response) -> Dict[str, Any]:
    ctx = current()
    if ctx.config.auth_disabled:
        raise HTTPException(409, {"reason": "auth_disabled"})
    if not ctx.login_throttle.allow(_client_ip(request)):
        raise HTTPException(429, {"reason": "too_many_attempts"})
    try:
        token, user = ctx.auth.login(body.email, body.password, body.otp, _client_ip(request), request.headers.get("user-agent", ""))
    except AuthError as exc:
        if exc.code == "invalid_credentials":
            ctx.store.audit("anonymous", "auth.login_failed", None, {"email": body.email.strip().lower()[:200], "ip": _client_ip(request)})
        _raise(exc)
    _set_cookie(response, token)
    ctx.store.audit(user.email, "auth.login", user.id, {"ip": _client_ip(request)})
    return _me(user)


@auth_router.post("/auth/logout")
def logout(request: Request, response: Response) -> Dict[str, bool]:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        current().auth.logout(token)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@auth_router.get("/auth/me")
def me(user: User = Depends(current_user)) -> Dict[str, Any]:
    return _me(user)


class ChangePasswordIn(BaseModel):
    current: str = Field(max_length=500)
    new: str = Field(max_length=500)


@auth_router.post("/auth/change-password")
def change_password(body: ChangePasswordIn, request: Request, user: User = Depends(current_user)) -> Dict[str, Any]:
    ctx = current()
    try:
        updated = ctx.auth.change_password(user.id, body.current, body.new, request.cookies.get(SESSION_COOKIE))
    except AuthError as exc:
        _raise(exc)
    ctx.audit("auth.password_change", user.id)
    return _me(updated)


@auth_router.post("/auth/mfa/setup")
def mfa_setup(user: User = Depends(current_user)) -> Dict[str, str]:
    try:
        secret, uri = current().auth.mfa_begin(user.id)
    except AuthError as exc:
        _raise(exc)
    return {"secret": secret, "uri": uri}


class CodeIn(BaseModel):
    code: str = Field(max_length=12)


@auth_router.post("/auth/mfa/confirm")
def mfa_confirm(body: CodeIn, user: User = Depends(current_user)) -> Dict[str, Any]:
    try:
        updated = current().auth.mfa_confirm(user.id, body.code)
    except AuthError as exc:
        _raise(exc)
    current().audit("auth.mfa_enabled", user.id)
    return _me(updated)


class PasswordIn(BaseModel):
    password: str = Field(max_length=500)


@auth_router.post("/auth/mfa/disable")
def mfa_disable(body: PasswordIn, user: User = Depends(current_user)) -> Dict[str, Any]:
    ctx = current()
    if ctx.auth.mfa_required_for(user):
        raise HTTPException(409, {"reason": "conflict", "message": "Two-step sign-in is required for your role."})
    try:
        updated = ctx.auth.mfa_disable(user.id, body.password)
    except AuthError as exc:
        _raise(exc)
    ctx.audit("auth.mfa_disabled", user.id)
    return _me(updated)


# ---- Admin: users and the audit log ---------------------------------------------------------------
class UserIn(BaseModel):
    email: str = Field(max_length=320)
    name: str = Field(min_length=1, max_length=200)
    role: str


class UserPatch(BaseModel):
    role: Optional[str] = None
    active: Optional[bool] = None


@admin_router.get("/admin/users", dependencies=ADMIN)
def list_users() -> List[Dict[str, Any]]:
    return [u.public() for u in current().auth.list_users()]


@admin_router.post("/admin/users", dependencies=ADMIN)
def create_user(body: UserIn) -> Dict[str, Any]:
    ctx = current()
    try:
        user, temporary = ctx.auth.create_user(body.email, body.name, body.role)
    except AuthError as exc:
        _raise(exc)
    ctx.audit("user.create", user.id, {"email": user.email, "role": user.role})
    return {"user": user.public(), "temporary_password": temporary}  # shown once: it is not stored in readable form


@admin_router.patch("/admin/users/{user_id}")
def update_user(user_id: str, body: UserPatch, admin: User = Depends(current_user)) -> Dict[str, Any]:
    ctx = current()
    if admin.role != "admin":
        raise HTTPException(403, {"reason": "role_not_allowed"})
    if admin.id == user_id and body.active is False:
        raise HTTPException(409, {"reason": "conflict", "message": "You cannot deactivate your own account."})
    try:
        user = ctx.auth.update_user(user_id, body.role, body.active)
    except AuthError as exc:
        _raise(exc)
    ctx.audit("user.update", user_id, {"role": body.role, "active": body.active})
    return user.public()


@admin_router.post("/admin/users/{user_id}/reset-password", dependencies=ADMIN)
def reset_password(user_id: str) -> Dict[str, Any]:
    ctx = current()
    try:
        user, temporary = ctx.auth.reset_password(user_id)
    except AuthError as exc:
        _raise(exc)
    ctx.audit("user.reset_password", user_id)
    return {"user": user.public(), "temporary_password": temporary}


@admin_router.post("/admin/users/{user_id}/reset-mfa", dependencies=ADMIN)
def reset_mfa(user_id: str) -> Dict[str, Any]:
    ctx = current()
    try:
        user = ctx.auth.reset_mfa(user_id)
    except AuthError as exc:
        _raise(exc)
    ctx.audit("user.reset_mfa", user_id)
    return user.public()


@admin_router.delete("/admin/sessions/{session_id}")
def delete_candidate_data(session_id: str, admin: User = Depends(current_user)) -> Dict[str, bool]:
    """Deletion request: removes the candidate's session, scores, recordings, name and email. Cannot be undone."""
    from .retention import delete_candidate
    if admin.role != "admin":
        raise HTTPException(403, {"reason": "role_not_allowed"})
    if not delete_candidate(current(), session_id, admin.email):
        raise HTTPException(404, {"reason": "not_found"})
    return {"deleted": True}


@admin_router.get("/admin/audit", dependencies=ADMIN)
def audit_log(limit: int = 200, action: Optional[str] = None) -> List[Dict[str, Any]]:
    return current().store.audit_entries(min(max(limit, 1), 1000), action)
