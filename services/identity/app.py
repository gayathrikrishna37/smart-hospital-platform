"""Identity and Access service: sign-in, token issue, roles, audit of access."""
import hashlib
import hmac
import os

from fastapi import Depends
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, String, select
from sqlalchemy.orm import Mapped, mapped_column

from common import http
from common.auth import ROLES, User, create_token, current_user, require_role
from common.errors import AppError
from common.kit import ServiceKit, row
from common.logging import log
from common.synthetic import USERS
from common.telemetry import metrics

kit = ServiceKit("identity-service", "identity")
r = kit.router


class UserAccount(kit.Base):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(String(64), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(32))
    display_name: Mapped[str] = mapped_column(String(100))
    patient_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    doctor_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


def hash_pw(pw: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 120_000)
    return salt.hex() + "$" + dk.hex()


def verify_pw(pw: str, stored: str) -> bool:
    salt, dk = stored.split("$")
    return hmac.compare_digest(hash_pw(pw, bytes.fromhex(salt)).split("$")[1], dk)


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class SignupIn(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    first_name: str
    last_name: str
    dob: str
    gender: str = "other"
    phone: str
    email: str | None = None
    consent_treatment: bool = True
    consent_data: bool = True


def _token_response(u: UserAccount):
    tok = create_token(u.username, u.role, u.display_name, u.patient_id, u.doctor_id)
    return {"access_token": tok, "token_type": "bearer", "expires_in": 3600,
            "user": {"username": u.username, "role": u.role, "name": u.display_name,
                     "patient_id": u.patient_id, "doctor_id": u.doctor_id}}


@r.post("/auth/login")
def login(body: LoginIn):
    with kit.session() as s:
        u = s.get(UserAccount, body.username.lower())
        if not u or not u.active or not verify_pw(body.password, u.password_hash):
            metrics.inc("sh.auth.failures", reason="bad_credentials", service="identity")
            kit.audit(s, User(sub="anonymous", role="anonymous"), "auth.login_failed", "auth", outcome="denied")
            raise AppError("AUTH_INVALID", "Incorrect username or password", 401)
        kit.audit(s, User(sub=u.username, role=u.role), "auth.login", "auth")
        metrics.inc("sh.auth.logins", role=u.role)
        return _token_response(u)


@r.post("/auth/signup", status_code=201)
def signup(body: SignupIn):
    """Patient self-registration from the public website: creates the patient record then the account."""
    with kit.session() as s:
        if s.get(UserAccount, body.username.lower()):
            raise AppError("DB_CONFLICT", "Username already taken", 409)
    p = http.call("patient", "POST", "/v1/patients", json=body.model_dump(exclude={"username", "password"}))
    with kit.session() as s:
        u = UserAccount(username=body.username.lower(), password_hash=hash_pw(body.password), role="patient",
                        display_name=f"{body.first_name}", patient_id=p["id"])
        s.add(u)
        kit.audit(s, User(sub=u.username, role="patient"), "auth.signup", "auth", patient_id=p["id"])
        return _token_response(u)


@r.get("/auth/me")
def me(user: User = Depends(current_user)):
    return {"username": user.sub, "role": user.role, "name": user.name, "patient_id": user.patient_id,
            "doctor_id": user.doctor_id}


@r.get("/roles")
def roles():
    return ROLES


@r.get("/users")
def list_users(user=Depends(require_role("admin"))):
    with kit.session() as s:
        return [row(u, "password_hash") for u in s.scalars(select(UserAccount))]


@r.post("/users/{username}/disable")
def disable_user(username: str, user=Depends(require_role("admin"))):
    with kit.session() as s:
        u = s.get(UserAccount, username)
        if not u:
            raise AppError("NOT_FOUND", "user not found", 404)
        u.active = False
        kit.audit(s, user, "user.disable", f"user/{username}")
        log("security.account_disabled", "WARNING", user_role=u.role)
        return {"username": username, "active": False}


def seed(s):
    if s.scalar(select(UserAccount).limit(1)):
        return
    for username, role, name, pid, did in USERS:
        s.add(UserAccount(username=username, password_hash=hash_pw("Pass@123"), role=role,
                          display_name=name, patient_id=pid, doctor_id=did))


app = kit.create_app(seed)
