"""JWT validation, role checks and patient-scope checks (defence in depth inside every service)."""
import time
from dataclasses import dataclass

import jwt
from fastapi import Depends, Request

from . import config
from . import logging as slog
from .context import user_role_var
from .errors import AppError
from .telemetry import metrics

ROLES = ["patient", "receptionist", "doctor", "nurse", "lab_technician", "pharmacist",
         "billing_officer", "admin", "sre"]
STAFF = ["receptionist", "doctor", "nurse", "lab_technician", "pharmacist", "billing_officer", "admin"]
CLINICAL = ["doctor", "nurse"]

_denied_hooks: list = []


@dataclass
class User:
    sub: str
    role: str
    name: str = ""
    patient_id: str | None = None
    doctor_id: str | None = None
    token: str | None = None


def create_token(sub, role, name="", patient_id=None, doctor_id=None, ttl=None) -> str:
    now = int(time.time())
    payload = {"sub": sub, "role": role, "name": name, "iat": now, "exp": now + (ttl or config.TOKEN_TTL_SEC),
               "iss": config.JWT_ISSUER, "aud": config.JWT_AUDIENCE}
    if patient_id:
        payload["patient_id"] = patient_id
    if doctor_id:
        payload["doctor_id"] = doctor_id
    return jwt.encode(payload, config.JWT_SECRET, algorithm="HS256")


def decode_token(token: str) -> dict:
    return jwt.decode(token, config.JWT_SECRET, algorithms=["HS256"],
                      audience=config.JWT_AUDIENCE, issuer=config.JWT_ISSUER)


def set_denied_hook(fn) -> None:
    _denied_hooks.append(fn)


def _auth_fail(reason: str, request: Request):
    metrics.inc("sh.auth.failures", reason=reason, service=slog.SERVICE)
    slog.log("auth.invalid", "WARNING", error_code="AUTH_INVALID", reason=reason,
             operation=f"{request.method} {request.url.path}",
             source=request.headers.get("x-forwarded-for") or (request.client.host if request.client else None))
    raise AppError("AUTH_INVALID", "Authentication required" if reason == "missing" else "Invalid or expired token", 401)


async def current_user(request: Request) -> User:
    h = request.headers.get("authorization", "")
    if not h.lower().startswith("bearer "):
        _auth_fail("missing", request)
    tok = h[7:]
    try:
        p = decode_token(tok)
    except jwt.ExpiredSignatureError:
        _auth_fail("expired", request)
    except jwt.InvalidTokenError:
        _auth_fail("invalid_signature", request)
    user_role_var.set(p.get("role"))
    return User(sub=p["sub"], role=p["role"], name=p.get("name", ""), patient_id=p.get("patient_id"),
                doctor_id=p.get("doctor_id"), token=tok)


def deny(user: User, operation: str, reason: str, patient_id: str | None = None):
    metrics.inc("sh.auth.failures", reason="forbidden", service=slog.SERVICE)
    metrics.inc("sh.auth.forbidden", role=user.role, service=slog.SERVICE)
    slog.log("access.denied", "WARNING", error_code="AUTH_FORBIDDEN", user_role=user.role,
             operation=operation, audit=True, patient_ref=slog.patient_ref(patient_id))
    for hook in _denied_hooks:
        try:
            hook(user, operation, reason, patient_id)
        except Exception:
            pass
    raise AppError("AUTH_FORBIDDEN", "You do not have permission for this action", 403)


def require_role(*roles: str):
    def dep(request: Request, user: User = Depends(current_user)) -> User:
        if user.role == "service" or user.role in roles:
            return user
        deny(user, f"{request.method} {request.url.path}", f"role {user.role} not allowed")
    return dep


def ensure_patient_scope(user: User, patient_id: str, operation: str = "patient-scope"):
    if user.role == "patient" and user.patient_id != patient_id:
        deny(user, operation, "patient scope", patient_id)


_svc_token: dict = {"tok": None, "exp": 0}


def service_token() -> str:
    if time.time() > _svc_token["exp"] - 60:
        _svc_token["tok"] = create_token(f"svc:{slog.SERVICE}", "service", slog.SERVICE, ttl=3600)
        _svc_token["exp"] = time.time() + 3600
    return _svc_token["tok"]
