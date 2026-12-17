"""Patient service: registration, demographics, consent, search."""
import datetime as dt

from fastapi import Depends
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, DateTime, String, func, or_, select
from sqlalchemy.orm import Mapped, mapped_column

from common.auth import User, ensure_patient_scope, require_role
from common.errors import AppError, not_found
from common.kit import ServiceKit, row, utcnow
from common.synthetic import PATIENTS

kit = ServiceKit("patient-service", "patient")
r = kit.router
MINIMAL_ROLES = {"lab_technician", "pharmacist", "billing_officer"}


class Patient(kit.Base):
    __tablename__ = "patients"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    first_name: Mapped[str] = mapped_column(String(60))
    last_name: Mapped[str] = mapped_column(String(60))
    dob: Mapped[str] = mapped_column(String(10))
    gender: Mapped[str] = mapped_column(String(16), default="other")
    phone: Mapped[str] = mapped_column(String(32))
    email: Mapped[str | None] = mapped_column(String(120), nullable=True)
    address: Mapped[str | None] = mapped_column(String(200), nullable=True)
    blood_group: Mapped[str | None] = mapped_column(String(4), nullable=True)
    insurance_provider: Mapped[str | None] = mapped_column(String(60), nullable=True)
    insurance_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    emergency_contact: Mapped[str | None] = mapped_column(String(100), nullable=True)
    preferred_language: Mapped[str] = mapped_column(String(20), default="English")
    reminder_channel: Mapped[str] = mapped_column(String(10), default="sms")
    consent_treatment: Mapped[bool] = mapped_column(Boolean, default=True)
    consent_data: Mapped[bool] = mapped_column(Boolean, default=True)
    consent_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class PatientIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=60)
    last_name: str = Field(min_length=1, max_length=60)
    dob: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    gender: str = "other"
    phone: str = Field(min_length=6, max_length=32)
    email: str | None = None
    address: str | None = None
    blood_group: str | None = None
    insurance_provider: str | None = None
    insurance_id: str | None = None
    emergency_contact: str | None = None
    consent_treatment: bool = True
    consent_data: bool = True


class PatientUpdate(BaseModel):
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    emergency_contact: str | None = None
    insurance_provider: str | None = None
    insurance_id: str | None = None
    preferred_language: str | None = None
    reminder_channel: str | None = None


def _view(p: Patient, user: User) -> dict:
    d = row(p)
    d["name"] = f"{p.first_name} {p.last_name}"
    if user.role in MINIMAL_ROLES:  # data minimisation for non-clinical roles
        keep = {"id", "name", "dob", "gender"} | ({"insurance_provider", "insurance_id"} if user.role == "billing_officer" else set())
        d = {k: v for k, v in d.items() if k in keep}
    return d


@r.post("/patients", status_code=201)
def register(body: PatientIn, user=Depends(require_role("receptionist", "admin", "nurse"))):
    with kit.session() as s:
        dup = s.scalar(select(Patient).where(func.lower(Patient.first_name) == body.first_name.lower(),
                                             func.lower(Patient.last_name) == body.last_name.lower(),
                                             Patient.dob == body.dob, Patient.phone == body.phone))
        if dup:
            raise AppError("DUPLICATE_PATIENT", f"Patient already registered as {dup.id}", 409, {"patient_id": dup.id})
        n = (s.scalar(select(func.count()).select_from(Patient)) or 0) + 1001
        pid = f"P-{n}"
        while s.get(Patient, pid):
            n += 1
            pid = f"P-{n}"
        p = Patient(id=pid, **body.model_dump())
        s.add(p)
        kit.publish(s, "PatientRegistered", {"has_insurance": bool(body.insurance_id)}, patient_id=pid)
        kit.audit(s, user, "patient.create", f"patient/{pid}", pid)
        return _view(p, user)


@r.get("/patients")
def search(q: str = "", page: int = 1, size: int = 20,
           user=Depends(require_role("receptionist", "doctor", "nurse", "admin", "billing_officer", "lab_technician", "pharmacist"))):
    with kit.session() as s:
        stmt = select(Patient)
        if q:
            like = f"%{q.lower()}%"
            stmt = stmt.where(or_(func.lower(Patient.first_name).like(like), func.lower(Patient.last_name).like(like),
                                  func.lower(Patient.id).like(like), Patient.phone.like(f"%{q}%")))
        total = s.scalar(select(func.count()).select_from(stmt.subquery()))
        items = s.scalars(stmt.order_by(Patient.created_at.desc()).offset((page - 1) * size).limit(min(size, 100))).all()
        kit.audit(s, user, "patient.search", "patients", purpose="search")
        return {"items": [_view(p, user) for p in items], "total": total, "page": page}


@r.get("/patients/{pid}")
def get_patient(pid: str, user=Depends(require_role("patient", "receptionist", "doctor", "nurse", "admin",
                                                     "billing_officer", "lab_technician", "pharmacist"))):
    ensure_patient_scope(user, pid, f"GET /v1/patients/{pid}")
    with kit.session() as s:
        p = s.get(Patient, pid)
        if not p:
            raise not_found("patient")
        kit.audit(s, user, "patient.read", f"patient/{pid}", pid)
        return _view(p, user)


@r.put("/patients/{pid}")
def update_patient(pid: str, body: PatientUpdate, user=Depends(require_role("patient", "receptionist", "admin"))):
    ensure_patient_scope(user, pid, f"PUT /v1/patients/{pid}")
    with kit.session() as s:
        p = s.get(Patient, pid)
        if not p:
            raise not_found("patient")
        for k, v in body.model_dump(exclude_none=True).items():
            setattr(p, k, v)
        kit.audit(s, user, "patient.update", f"patient/{pid}", pid)
        return _view(p, user)


@r.get("/stats")
def stats(user=Depends(require_role("admin"))):
    with kit.session() as s:
        return {"patients": s.scalar(select(func.count()).select_from(Patient))}


def seed(s):
    if s.scalar(select(Patient).limit(1)):
        return
    for p in PATIENTS:
        s.add(Patient(**p))


app = kit.create_app(seed)
