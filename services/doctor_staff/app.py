"""Doctor and Staff service: departments, doctors, schedules and availability slots."""
import datetime as dt

from fastapi import Depends
from pydantic import BaseModel
from sqlalchemy import Float, Integer, String, Text, func, select
from sqlalchemy.orm import Mapped, mapped_column

from common.auth import require_role
from common.errors import not_found
from common.kit import ServiceKit, row
from common.synthetic import DEPARTMENTS, DOCTORS

kit = ServiceKit("doctor-staff-service", "doctor_staff")
r = kit.router
SLOT_TIMES = ["09:00", "09:30", "10:00", "10:30", "11:00", "11:30", "12:00", "14:00", "14:30", "15:00", "15:30", "16:00", "16:30"]


class Department(kit.Base):
    __tablename__ = "departments"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(Text)
    icon: Mapped[str] = mapped_column(String(20))
    location: Mapped[str] = mapped_column(String(60))


class Doctor(kit.Base):
    __tablename__ = "doctors"
    id: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    department_id: Mapped[str] = mapped_column(String(40), index=True)
    qualification: Mapped[str] = mapped_column(String(100))
    experience_years: Mapped[int] = mapped_column(Integer)
    fee: Mapped[float] = mapped_column(Float)
    rating: Mapped[float] = mapped_column(Float)
    languages: Mapped[str] = mapped_column(String(80), default="English, Hindi")


class Slot(kit.Base):
    __tablename__ = "slots"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    doctor_id: Mapped[str] = mapped_column(String(10), index=True)
    department_id: Mapped[str] = mapped_column(String(40), index=True)
    date: Mapped[str] = mapped_column(String(10), index=True)
    start: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(12), default="free")  # free | booked | blocked


def _ensure_slots(s, date: str):
    if s.scalar(select(func.count()).select_from(Slot).where(Slot.date == date)):
        return
    if dt.date.fromisoformat(date).weekday() == 6:  # Sunday: emergency only
        docs = s.scalars(select(Doctor).where(Doctor.department_id == "emergency")).all()
    else:
        docs = s.scalars(select(Doctor)).all()
    for d in docs:
        for t in SLOT_TIMES:
            s.add(Slot(id=f"S-{d.id}-{date.replace('-', '')}{t.replace(':', '')}", doctor_id=d.id,
                       department_id=d.department_id, date=date, start=f"{date}T{t}"))
    s.flush()


def _doctor_view(d: Doctor, dept_names: dict):
    v = row(d)
    v["department"] = dept_names.get(d.department_id, d.department_id)
    return v


@r.get("/departments")
def departments():
    with kit.session() as s:
        counts = dict(s.execute(select(Doctor.department_id, func.count()).group_by(Doctor.department_id)).all())
        return [dict(row(d), doctors=counts.get(d.id, 0)) for d in s.scalars(select(Department))]


@r.get("/doctors")
def doctors(department: str | None = None):
    with kit.session() as s:
        names = {d.id: d.name for d in s.scalars(select(Department))}
        stmt = select(Doctor)
        if department:
            stmt = stmt.where(Doctor.department_id == department)
        return [_doctor_view(d, names) for d in s.scalars(stmt)]


@r.get("/doctors/{did}")
def doctor(did: str):
    with kit.session() as s:
        d = s.get(Doctor, did)
        if not d:
            raise not_found("doctor")
        return _doctor_view(d, {x.id: x.name for x in s.scalars(select(Department))})


@r.get("/doctors/{did}/slots")
def doctor_slots(did: str, date: str):
    with kit.session() as s:
        _ensure_slots(s, date)
        return [row(x) for x in s.scalars(select(Slot).where(Slot.doctor_id == did, Slot.date == date).order_by(Slot.start))]


@r.get("/slots")
def slots(date: str, department: str | None = None, doctor_id: str | None = None, status: str | None = None):
    with kit.session() as s:
        _ensure_slots(s, date)
        stmt = select(Slot).where(Slot.date == date)
        if department:
            stmt = stmt.where(Slot.department_id == department)
        if doctor_id:
            stmt = stmt.where(Slot.doctor_id == doctor_id)
        if status:
            stmt = stmt.where(Slot.status == status)
        docs = {d.id: d for d in s.scalars(select(Doctor))}
        out = []
        for x in s.scalars(stmt.order_by(Slot.start)):
            d = docs.get(x.doctor_id)
            out.append(dict(row(x), doctor_name=d.name if d else "", fee=d.fee if d else 0))
        return out


@r.get("/slots/{sid}")
def slot(sid: str):
    with kit.session() as s:
        x = s.get(Slot, sid)
        if not x:
            parts = sid.split("-")  # lazily create the date if needed
            if len(parts) >= 4 and len(parts[3]) == 12:
                ds = parts[3]
                _ensure_slots(s, f"{ds[:4]}-{ds[4:6]}-{ds[6:8]}")
                x = s.get(Slot, sid)
        if not x:
            raise not_found("slot")
        d = s.get(Doctor, x.doctor_id)
        return dict(row(x), doctor_name=d.name, fee=d.fee)


class SlotIn(BaseModel):
    doctor_id: str
    date: str
    time: str


@r.post("/slots", status_code=201)
def create_slot(body: SlotIn, user=Depends(require_role("admin", "receptionist"))):
    with kit.session() as s:
        d = s.get(Doctor, body.doctor_id)
        if not d:
            raise not_found("doctor")
        sid = f"S-{d.id}-{body.date.replace('-', '')}{body.time.replace(':', '')}"
        x = s.get(Slot, sid) or Slot(id=sid, doctor_id=d.id, department_id=d.department_id, date=body.date,
                                      start=f"{body.date}T{body.time}")
        x.status = "free"
        s.merge(x)
        kit.audit(s, user, "slot.create", f"slot/{sid}")
        return row(x)


@r.put("/slots/{sid}/block")
def block_slot(sid: str, user=Depends(require_role("admin", "receptionist"))):
    with kit.session() as s:
        x = s.get(Slot, sid)
        if not x:
            raise not_found("slot")
        x.status = "blocked"
        kit.audit(s, user, "slot.block", f"slot/{sid}")
        return row(x)


@kit.on("AppointmentBooked", "AppointmentRescheduled", "AppointmentCancelled")
def on_appointment(s, env):
    d = env["data"]
    if env["event_type"] in ("AppointmentCancelled", "AppointmentRescheduled") and d.get("old_slot_id"):
        x = s.get(Slot, d["old_slot_id"])
        if x and x.status == "booked":
            x.status = "free"
    if env["event_type"] == "AppointmentCancelled" and d.get("slot_id"):
        x = s.get(Slot, d["slot_id"])
        if x:
            x.status = "free"
    if env["event_type"] in ("AppointmentBooked", "AppointmentRescheduled") and d.get("slot_id"):
        x = s.get(Slot, d["slot_id"])
        if x:
            x.status = "booked"


def seed(s):
    if not s.scalar(select(Department).limit(1)):
        for did, name, desc, icon, loc in DEPARTMENTS:
            s.add(Department(id=did, name=name, description=desc, icon=icon, location=loc))
        for did, name, dept, q, exp, fee, rating in DOCTORS:
            s.add(Doctor(id=did, name=name, department_id=dept, qualification=q, experience_years=exp, fee=fee, rating=rating))
        s.flush()
    for i in range(14):
        _ensure_slots(s, (dt.date.today() + dt.timedelta(days=i)).isoformat())


app = kit.create_app(seed)
