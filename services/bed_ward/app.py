"""Bed and Ward service: wards, beds, admission, transfer, discharge, occupancy.
A bed can belong to one patient at a time (conditional update -> 409 on race)."""
import datetime as dt
import math

from fastapi import Depends
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, Float, String, func, select, update
from sqlalchemy.orm import Mapped, mapped_column

from common.auth import require_role
from common.errors import AppError, not_found
from common.kit import ServiceKit, new_id, row, utcnow
from common.synthetic import PATIENTS, WARDS
from common.telemetry import metrics

kit = ServiceKit("bed-ward-service", "bed_ward")
r = kit.router


class Ward(kit.Base):
    __tablename__ = "wards"
    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    type: Mapped[str] = mapped_column(String(16))
    floor: Mapped[str] = mapped_column(String(4))
    daily_rate: Mapped[float] = mapped_column(Float)


class Bed(kit.Base):
    __tablename__ = "beds"
    id: Mapped[str] = mapped_column(String(20), primary_key=True)
    ward_id: Mapped[str] = mapped_column(String(12), index=True)
    status: Mapped[str] = mapped_column(String(12), default="available")  # available|occupied|cleaning|maintenance
    patient_id: Mapped[str | None] = mapped_column(String(16), nullable=True)


class Admission(kit.Base):
    __tablename__ = "admissions"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(16), index=True)
    bed_id: Mapped[str] = mapped_column(String(20))
    ward_id: Mapped[str] = mapped_column(String(12))
    doctor_id: Mapped[str | None] = mapped_column(String(10), nullable=True)
    department_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    reason: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(12), default="admitted")
    admitted_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    discharged_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class AdmitIn(BaseModel):
    patient_id: str
    ward_id: str | None = None
    bed_id: str | None = None
    doctor_id: str | None = None
    department_id: str | None = None
    reason: str = Field(default="", max_length=200)


class TransferIn(BaseModel):
    bed_id: str


class BedStatusIn(BaseModel):
    status: str = Field(pattern="^(available|cleaning|maintenance)$")


def _occupancy(s):
    out = []
    for w in s.scalars(select(Ward)):
        beds = s.scalars(select(Bed).where(Bed.ward_id == w.id)).all()
        occ = sum(b.status == "occupied" for b in beds)
        ratio = round(occ / len(beds), 3) if beds else 0
        metrics.gauge("sh.beds.occupancy_ratio", ratio, ward=w.id)
        out.append(dict(row(w), beds=len(beds), occupied=occ, available=sum(b.status == "available" for b in beds),
                        cleaning=sum(b.status == "cleaning" for b in beds), occupancy=ratio))
    return out


def _claim_bed(s, bed_id: str, pid: str) -> Bed:
    res = s.execute(update(Bed).where(Bed.id == bed_id, Bed.status == "available").values(status="occupied", patient_id=pid))
    if res.rowcount != 1:
        raise AppError("DB_CONFLICT", "Bed is not available", 409)
    return s.get(Bed, bed_id)


@r.get("/wards")
def wards(user=Depends(require_role("nurse", "doctor", "admin", "receptionist"))):
    with kit.session() as s:
        return _occupancy(s)


@r.get("/occupancy")
def occupancy(user=Depends(require_role("nurse", "doctor", "admin", "receptionist"))):
    with kit.session() as s:
        ws = _occupancy(s)
        tot = sum(w["beds"] for w in ws)
        occ = sum(w["occupied"] for w in ws)
        return {"wards": ws, "beds": tot, "occupied": occ, "occupancy": round(occ / tot, 3) if tot else 0}


@r.get("/beds")
def beds(ward_id: str | None = None, status: str | None = None, user=Depends(require_role("nurse", "doctor", "admin", "receptionist"))):
    with kit.session() as s:
        stmt = select(Bed)
        if ward_id:
            stmt = stmt.where(Bed.ward_id == ward_id)
        if status:
            stmt = stmt.where(Bed.status == status)
        return [row(b) for b in s.scalars(stmt.order_by(Bed.id))]


@r.put("/beds/{bid}")
def set_bed(bid: str, body: BedStatusIn, user=Depends(require_role("nurse", "admin"))):
    with kit.session() as s:
        b = s.get(Bed, bid)
        if not b:
            raise not_found("bed")
        if b.status == "occupied":
            raise AppError("INVALID_STATE", "Bed is occupied; discharge or transfer first", 409)
        b.status = body.status
        return row(b)


@r.post("/admissions", status_code=201)
def admit(body: AdmitIn, user=Depends(require_role("nurse", "doctor", "admin"))):
    with kit.session() as s:
        if s.scalar(select(Admission).where(Admission.patient_id == body.patient_id, Admission.status == "admitted")):
            raise AppError("DB_CONFLICT", "Patient is already admitted", 409)
        bed_id = body.bed_id
        if not bed_id:
            if not body.ward_id:
                raise AppError("VALIDATION_ERROR", "ward_id or bed_id is required", 422)
            b = s.scalar(select(Bed).where(Bed.ward_id == body.ward_id, Bed.status == "available").order_by(Bed.id))
            if not b:
                raise AppError("NO_BED", "No bed available in this ward", 409)
            bed_id = b.id
        bed = _claim_bed(s, bed_id, body.patient_id)
        w = s.get(Ward, bed.ward_id)
        a = Admission(id=new_id("ADM"), patient_id=body.patient_id, bed_id=bed.id, ward_id=bed.ward_id,
                      doctor_id=body.doctor_id or user.doctor_id, department_id=body.department_id, reason=body.reason)
        s.add(a)
        kit.publish(s, "PatientAdmitted", {"admission_id": a.id, "bed_id": bed.id, "ward_id": w.id, "ward_name": w.name,
                                           "doctor_id": a.doctor_id, "department_id": a.department_id, "reason": a.reason},
                    patient_id=a.patient_id)
        kit.audit(s, user, "admission.create", f"admission/{a.id}", a.patient_id)
        _occupancy(s)
        return row(a)


@r.get("/admissions")
def admissions(status: str | None = None, patient_id: str | None = None, user=Depends(require_role("nurse", "doctor", "admin", "billing_officer"))):
    with kit.session() as s:
        stmt = select(Admission)
        if status:
            stmt = stmt.where(Admission.status == status)
        if patient_id:
            stmt = stmt.where(Admission.patient_id == patient_id)
        wards_ = {w.id: w.name for w in s.scalars(select(Ward))}
        return [dict(row(a), ward_name=wards_.get(a.ward_id)) for a in s.scalars(stmt.order_by(Admission.admitted_at.desc()).limit(200))]


@r.post("/admissions/{aid}/transfer")
def transfer(aid: str, body: TransferIn, user=Depends(require_role("nurse", "doctor"))):
    with kit.session() as s:
        a = s.get(Admission, aid)
        if not a or a.status != "admitted":
            raise not_found("active admission")
        new = _claim_bed(s, body.bed_id, a.patient_id)
        old = s.get(Bed, a.bed_id)
        old.status, old.patient_id = "cleaning", None
        a.bed_id, a.ward_id = new.id, new.ward_id
        kit.audit(s, user, "admission.transfer", f"admission/{aid}", a.patient_id)
        _occupancy(s)
        return row(a)


@r.post("/admissions/{aid}/discharge")
def discharge(aid: str, user=Depends(require_role("nurse", "doctor"))):
    with kit.session() as s:
        a = s.get(Admission, aid)
        if not a or a.status != "admitted":
            raise not_found("active admission")
        a.status, a.discharged_at = "discharged", utcnow()
        b = s.get(Bed, a.bed_id)
        b.status, b.patient_id = "cleaning", None
        w = s.get(Ward, a.ward_id)
        days = max(1, math.ceil((a.discharged_at - a.admitted_at).total_seconds() / 86400))
        kit.publish(s, "PatientDischarged", {"admission_id": a.id, "bed_id": a.bed_id, "ward_name": w.name,
                                             "daily_rate": w.daily_rate, "days": days}, patient_id=a.patient_id)
        kit.audit(s, user, "admission.discharge", f"admission/{aid}", a.patient_id)
        _occupancy(s)
        return row(a)


@r.post("/admissions/{aid}/cancel")
def cancel(aid: str, user=Depends(require_role("nurse", "doctor", "admin"))):
    """Saga compensation for a cancelled admission: free the bed and tell Billing to reverse charges."""
    with kit.session() as s:
        a = s.get(Admission, aid)
        if not a or a.status != "admitted":
            raise not_found("active admission")
        a.status = "cancelled"
        b = s.get(Bed, a.bed_id)
        b.status, b.patient_id = "available", None
        kit.publish(s, "AdmissionCancelled", {"admission_id": a.id}, patient_id=a.patient_id)
        kit.audit(s, user, "admission.cancel", f"admission/{aid}", a.patient_id)
        return row(a)


def seed(s):
    if s.scalar(select(Ward).limit(1)):
        return
    for wid, name, typ, floor, rate, n in WARDS:
        s.add(Ward(id=wid, name=name, type=typ, floor=floor, daily_rate=rate))
        for i in range(1, n + 1):
            s.add(Bed(id=f"{wid}-B{i:02d}", ward_id=wid))
    s.flush()
    # synthetic current in-patients
    beds_ = s.scalars(select(Bed).order_by(Bed.id)).all()
    for i, p in enumerate(PATIENTS[6:20]):
        b = beds_[i * 3 % len(beds_)]
        if b.status != "available":
            continue
        b.status, b.patient_id = "occupied", p["id"]
        s.add(Admission(id=f"ADM-S{i:03d}", patient_id=p["id"], bed_id=b.id, ward_id=b.ward_id, reason="Observation",
                        admitted_at=utcnow() - dt.timedelta(days=i % 4, hours=3)))
    beds_[5].status = "cleaning"


app = kit.create_app(seed)
