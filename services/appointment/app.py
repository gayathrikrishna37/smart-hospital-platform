"""Appointment service: search, book, reschedule, cancel, check-in, walk-ins, waiting list.
Double booking is prevented by a UNIQUE constraint on active_slot (409 on race)."""
import datetime as dt

from fastapi import Depends
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, String, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from common import http
from common.auth import User, ensure_patient_scope, require_role
from common.errors import AppError, not_found
from common.kit import ServiceKit, new_id, row, utcnow
from common.telemetry import metrics

kit = ServiceKit("appointment-service", "appointment")
r = kit.router
BOOKERS = ("patient", "receptionist", "admin")


class Appointment(kit.Base):
    __tablename__ = "appointments"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(16), index=True)
    doctor_id: Mapped[str] = mapped_column(String(10), index=True)
    doctor_name: Mapped[str] = mapped_column(String(80), default="")
    department_id: Mapped[str] = mapped_column(String(40), index=True)
    slot_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    active_slot: Mapped[str | None] = mapped_column(String(40), nullable=True, unique=True)
    slot_start: Mapped[str] = mapped_column(String(16), index=True)
    status: Mapped[str] = mapped_column(String(16), default="booked")
    channel: Mapped[str] = mapped_column(String(12), default="portal")
    kind: Mapped[str] = mapped_column(String(12), default="scheduled")  # scheduled | walkin
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    fee: Mapped[float | None] = mapped_column(nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    checked_in_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    consult_started_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class WaitingList(kit.Base):
    __tablename__ = "waiting_list"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(16))
    department_id: Mapped[str] = mapped_column(String(40))
    date: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(12), default="waiting")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class BookIn(BaseModel):
    slot_id: str
    patient_id: str | None = None
    reason: str | None = Field(default=None, max_length=200)
    channel: str = Field(default="portal", pattern="^(portal|agent|reception)$")


class RescheduleIn(BaseModel):
    slot_id: str


class WalkinIn(BaseModel):
    patient_id: str
    department_id: str
    reason: str | None = None


class WaitIn(BaseModel):
    patient_id: str | None = None
    department_id: str
    date: str


def _patient_for(user: User, pid: str | None) -> str:
    if user.role == "patient":
        return user.patient_id
    if not pid:
        raise AppError("VALIDATION_ERROR", "patient_id is required", 422)
    return pid


@r.get("/appointments/search")
def search(department: str, date: str, part: str | None = None, user=Depends(require_role(*BOOKERS, "nurse"))):
    slots = http.call("doctor_staff", "GET", "/v1/slots", params={"department": department, "date": date, "status": "free"})
    with kit.session() as s:
        taken = set(s.scalars(select(Appointment.active_slot).where(Appointment.slot_start.like(f"{date}%"))))
    now = dt.datetime.now().strftime("%Y-%m-%dT%H:%M")
    out = [x for x in slots if x["id"] not in taken and x["start"] > now]
    if part == "morning":
        out = [x for x in out if x["start"][11:13] < "12"]
    elif part == "afternoon":
        out = [x for x in out if x["start"][11:13] >= "12"]
    return out


def _book(s, user, slot, pid, reason, channel, kind="scheduled", status="booked"):
    a = Appointment(id=new_id("A"), patient_id=pid, doctor_id=slot["doctor_id"], doctor_name=slot.get("doctor_name", ""),
                    department_id=slot["department_id"], slot_id=slot["id"], active_slot=slot["id"],
                    slot_start=slot["start"], channel=channel, reason=reason, kind=kind, status=status, fee=slot.get("fee"))
    s.add(a)
    s.flush()  # raises IntegrityError on a concurrent booking of the same slot
    kit.publish(s, "AppointmentBooked", {"appointment_id": a.id, "doctor_id": a.doctor_id, "department_id": a.department_id,
                                         "slot_id": a.slot_id, "slot": a.slot_start, "channel": channel}, patient_id=pid)
    kit.audit(s, user, "appointment.create", f"appointment/{a.id}", pid)
    return a


@r.post("/appointments", status_code=201)
def book(body: BookIn, user=Depends(require_role(*BOOKERS))):
    pid = _patient_for(user, body.patient_id)
    slot = http.call("doctor_staff", "GET", f"/v1/slots/{body.slot_id}")
    if slot["status"] == "blocked":
        raise AppError("SLOT_UNAVAILABLE", "This slot is not available", 409)
    try:
        with kit.session() as s:
            a = _book(s, user, slot, pid, body.reason, body.channel)
            res = row(a)
    except IntegrityError:
        metrics.inc("sh.appointments.conflicts", department=slot["department_id"])
        raise AppError("DB_CONFLICT", "That slot was just taken. Please choose another.", 409)
    metrics.inc("sh.appointments.booked", channel=body.channel, department=slot["department_id"])
    return res


@r.post("/appointments/walkin", status_code=201)
def walkin(body: WalkinIn, user=Depends(require_role("receptionist", "admin", "nurse"))):
    today = dt.date.today().isoformat()
    slots = search(body.department_id, today, None, user)
    with kit.session() as s:
        if slots:
            try:
                a = _book(s, user, slots[0], body.patient_id, body.reason, "reception", "walkin", "checked_in")
            except IntegrityError:
                raise AppError("DB_CONFLICT", "Slot taken, retry", 409)
        else:  # no free slot: overbook as a walk-in without a slot
            a = Appointment(id=new_id("A"), patient_id=body.patient_id, doctor_id="", department_id=body.department_id,
                            slot_start=dt.datetime.now().strftime("%Y-%m-%dT%H:%M"), channel="reception", kind="walkin",
                            status="checked_in", reason=body.reason)
            s.add(a)
        a.checked_in_at = utcnow()
        s.flush()
        kit.publish(s, "PatientCheckedIn", {"appointment_id": a.id, "doctor_id": a.doctor_id,
                                            "department_id": a.department_id, "time": a.checked_in_at.isoformat()},
                    patient_id=a.patient_id)
        metrics.inc("sh.appointments.booked", channel="reception", department=body.department_id)
        return row(a)


@r.get("/appointments")
def list_appointments(patient_id: str | None = None, doctor_id: str | None = None, date: str | None = None,
                      status: str | None = None, department: str | None = None,
                      user=Depends(require_role("patient", "receptionist", "doctor", "nurse", "admin", "billing_officer"))):
    if user.role == "patient":
        patient_id = user.patient_id
    with kit.session() as s:
        stmt = select(Appointment)
        if patient_id:
            stmt = stmt.where(Appointment.patient_id == patient_id)
        if doctor_id:
            stmt = stmt.where(Appointment.doctor_id == doctor_id)
        if department:
            stmt = stmt.where(Appointment.department_id == department)
        if date:
            stmt = stmt.where(Appointment.slot_start.like(f"{date}%"))
        if status:
            stmt = stmt.where(Appointment.status.in_(status.split(",")))
        return [row(a, "active_slot") for a in s.scalars(stmt.order_by(Appointment.slot_start).limit(300))]


def _get(s, aid, user) -> Appointment:
    a = s.get(Appointment, aid)
    if not a:
        raise not_found("appointment")
    ensure_patient_scope(user, a.patient_id, f"appointment/{aid}")
    return a


@r.put("/appointments/{aid}")
def reschedule(aid: str, body: RescheduleIn, user=Depends(require_role(*BOOKERS))):
    slot = http.call("doctor_staff", "GET", f"/v1/slots/{body.slot_id}")
    try:
        with kit.session() as s:
            a = _get(s, aid, user)
            if a.status != "booked":
                raise AppError("INVALID_STATE", f"Cannot reschedule a {a.status} appointment", 409)
            old = a.slot_id
            a.active_slot = None
            s.flush()
            a.slot_id = a.active_slot = slot["id"]
            a.slot_start, a.doctor_id, a.doctor_name = slot["start"], slot["doctor_id"], slot.get("doctor_name", "")
            s.flush()
            kit.publish(s, "AppointmentRescheduled", {"appointment_id": a.id, "slot_id": a.slot_id, "old_slot_id": old,
                                                      "slot": a.slot_start, "doctor_id": a.doctor_id}, patient_id=a.patient_id)
            kit.audit(s, user, "appointment.reschedule", f"appointment/{aid}", a.patient_id)
            _offer_waitlist(s, a.department_id, old)
            return row(a, "active_slot")
    except IntegrityError:
        raise AppError("DB_CONFLICT", "That slot was just taken. Please choose another.", 409)


def _offer_waitlist(s, department_id, slot_id):
    if not slot_id:
        return None
    date = slot_id.split("-")[-1][:8]
    date = f"{date[:4]}-{date[4:6]}-{date[6:8]}"
    w = s.scalar(select(WaitingList).where(WaitingList.department_id == department_id, WaitingList.date == date,
                                           WaitingList.status == "waiting").order_by(WaitingList.created_at))
    if w:
        w.status = "offered"
        return w.patient_id
    return None


@r.post("/appointments/{aid}/cancel")
def cancel(aid: str, user=Depends(require_role(*BOOKERS))):
    with kit.session() as s:
        a = _get(s, aid, user)
        if a.status not in ("booked",):
            raise AppError("INVALID_STATE", f"Cannot cancel a {a.status} appointment", 409)
        a.status, a.active_slot = "cancelled", None
        offered = _offer_waitlist(s, a.department_id, a.slot_id)
        kit.publish(s, "AppointmentCancelled", {"appointment_id": a.id, "slot_id": a.slot_id, "slot": a.slot_start,
                                                "offered_to_waitlist": bool(offered)}, patient_id=a.patient_id)
        kit.audit(s, user, "appointment.cancel", f"appointment/{aid}", a.patient_id)
        metrics.inc("sh.appointments.cancelled", department=a.department_id)
        return row(a, "active_slot")


@r.post("/appointments/{aid}/checkin")
def checkin(aid: str, user=Depends(require_role("receptionist", "admin", "nurse"))):
    with kit.session() as s:
        a = _get(s, aid, user)
        if a.status != "booked":
            raise AppError("INVALID_STATE", f"Cannot check in a {a.status} appointment", 409)
        a.status, a.checked_in_at = "checked_in", utcnow()
        kit.publish(s, "PatientCheckedIn", {"appointment_id": a.id, "doctor_id": a.doctor_id, "department_id": a.department_id,
                                            "time": a.checked_in_at.isoformat(), "fee": a.fee}, patient_id=a.patient_id)
        kit.audit(s, user, "appointment.checkin", f"appointment/{aid}", a.patient_id)
        return row(a, "active_slot")


@r.post("/appointments/{aid}/start")
def start_consult(aid: str, user=Depends(require_role("doctor"))):
    with kit.session() as s:
        a = _get(s, aid, user)
        a.status, a.consult_started_at = "in_consultation", utcnow()
        if a.checked_in_at:
            metrics.observe("sh.opd.wait_ms", (a.consult_started_at - a.checked_in_at).total_seconds() * 1000,
                            department=a.department_id)
        return row(a, "active_slot")


@r.post("/appointments/{aid}/complete")
def complete(aid: str, user=Depends(require_role("doctor"))):
    with kit.session() as s:
        a = _get(s, aid, user)
        a.status = "completed"
        return row(a, "active_slot")


@r.post("/appointments/{aid}/noshow")
def noshow(aid: str, user=Depends(require_role("receptionist", "admin"))):
    with kit.session() as s:
        a = _get(s, aid, user)
        a.status, a.active_slot = "no_show", None
        metrics.inc("sh.appointments.noshow", department=a.department_id)
        return row(a, "active_slot")


@r.post("/waitlist", status_code=201)
def join_waitlist(body: WaitIn, user=Depends(require_role(*BOOKERS))):
    pid = _patient_for(user, body.patient_id)
    with kit.session() as s:
        w = WaitingList(id=new_id("W"), patient_id=pid, department_id=body.department_id, date=body.date)
        s.add(w)
        return row(w)


@r.get("/stats")
def stats(date: str | None = None, user=Depends(require_role("admin", "receptionist", "doctor", "nurse"))):
    date = date or dt.date.today().isoformat()
    with kit.session() as s:
        by_status = dict(s.execute(select(Appointment.status, func.count()).where(Appointment.slot_start.like(f"{date}%"))
                                   .group_by(Appointment.status)).all())
        by_channel = dict(s.execute(select(Appointment.channel, func.count()).group_by(Appointment.channel)).all())
        by_dept = dict(s.execute(select(Appointment.department_id, func.count()).where(Appointment.slot_start.like(f"{date}%"))
                                 .group_by(Appointment.department_id)).all())
        waits = [(a.consult_started_at - a.checked_in_at).total_seconds() / 60 for a in
                 s.scalars(select(Appointment).where(Appointment.consult_started_at.is_not(None), Appointment.checked_in_at.is_not(None)))]
        queue = s.scalar(select(func.count()).select_from(Appointment).where(Appointment.status == "checked_in")) or 0
        total = sum(by_status.values()) or 0
        noshow = by_status.get("no_show", 0)
        return {"date": date, "by_status": by_status, "by_channel": by_channel, "by_department": by_dept, "total": total,
                "waiting_now": queue, "avg_wait_min": round(sum(waits) / len(waits), 1) if waits else 0,
                "no_show_rate": round(noshow / total, 3) if total else 0,
                "waitlist": s.scalar(select(func.count()).select_from(WaitingList).where(WaitingList.status == "waiting")) or 0}


app = kit.create_app()
