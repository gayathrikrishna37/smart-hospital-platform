"""Notification service: templates, scheduled reminders (24h and 2h before visit), mock SMS/email/in-app
providers, delivery status and retries. Idempotent: one notification per (event, template)."""
import datetime as dt
import random
import time

from fastapi import Depends
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, Integer, String, Text, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from common import config
from common.auth import User, current_user, require_role
from common.errors import not_found
from common.kit import ServiceKit, new_id, row, utcnow
from common.logging import log
from common.telemetry import metrics

kit = ServiceKit("notification-service", "notification")
r = kit.router
FAIL_RATE = float(config.env("MOCK_PROVIDER_FAILURE_RATE", "0.05"))

TEMPLATES = {
    "appt_confirmed": "Your appointment {appointment_id} on {when} is confirmed. Please arrive 15 minutes early.",
    "appt_reminder_24h": "Reminder: appointment {appointment_id} tomorrow at {when}.",
    "appt_reminder_2h": "Reminder: appointment {appointment_id} in 2 hours ({when}).",
    "appt_cancelled": "Your appointment {appointment_id} on {when} was cancelled.",
    "appt_rescheduled": "Your appointment {appointment_id} has moved to {when}.",
    "welcome": "Welcome to CityCare Hospital. Your patient ID is {patient_id}.",
    "lab_ready_doctor": "Lab results ready for order {order_id}{abn}.",
    "critical_doctor": "CRITICAL lab value: {test} ({flag}) on order {order_id}. Please acknowledge immediately.",
    "stock_low": "Stock low: {drug_name} at {level} (reorder level {reorder_level}).",
    "admitted": "Admission {admission_id} confirmed: bed {bed_id}.",
    "discharged": "You have been discharged ({admission_id}). Your bill and discharge instructions will follow.",
    "invoice": "Invoice {invoice_id} generated: INR {amount}.",
    "payment": "Payment received for invoice {invoice_id}: INR {amount}. Thank you.",
}


class Notification(kit.Base):
    __tablename__ = "notifications"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    dedup_key: Mapped[str] = mapped_column(String(100), unique=True)
    recipient_type: Mapped[str] = mapped_column(String(12))  # patient | doctor | role
    recipient: Mapped[str] = mapped_column(String(32), index=True)
    channel: Mapped[str] = mapped_column(String(8))
    template: Mapped[str] = mapped_column(String(32))
    body: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(8), default="normal")
    status: Mapped[str] = mapped_column(String(12), default="scheduled")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    send_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, index=True)
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    read: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class NotifyIn(BaseModel):
    recipient_type: str = Field(pattern="^(patient|doctor|role)$")
    recipient: str
    channel: str = Field(default="inapp", pattern="^(sms|email|inapp)$")
    body: str = Field(max_length=1000)
    priority: str = "normal"


def queue(s, env_or_key, template, rtype, recipient, channel="sms", send_at=None, priority="normal", **vals):
    key = f"{env_or_key}:{template}:{channel}"
    if s.scalar(select(Notification).where(Notification.dedup_key == key)):
        return None  # idempotent: never send twice for the same event
    n = Notification(id=new_id("NT"), dedup_key=key, recipient_type=rtype, recipient=recipient or "unknown", channel=channel,
                     template=template, body=TEMPLATES[template].format(**vals), priority=priority, send_at=send_at or utcnow())
    s.add(n)
    return n


def _local(iso_str: str) -> dt.datetime:
    return dt.datetime.fromisoformat(iso_str[:16])


def mock_provider_send(n: Notification) -> bool:
    if n.channel == "inapp":
        return True
    return random.random() >= FAIL_RATE


def sender_loop():
    while True:
        try:
            with kit.session() as s:
                due = s.scalars(select(Notification).where(Notification.status.in_(("scheduled", "retrying")),
                                                           Notification.send_at <= utcnow()).limit(50)).all()
                for n in due:
                    n.attempts += 1
                    if mock_provider_send(n):
                        n.status, n.sent_at = "sent", utcnow()
                        metrics.inc("sh.notifications.sent", channel=n.channel, template=n.template)
                    elif n.attempts >= 4:
                        n.status = "failed"
                        kit.failed_work(s, "notification", n.id, "NOTIFY_FAILED", f"{n.channel} provider failed 4 times")
                        metrics.inc("sh.notifications.failed", channel=n.channel)
                        log("notification.failed", "ERROR", error_code="NOTIFY_FAILED", channel=n.channel)
                    else:
                        n.status, n.send_at = "retrying", utcnow() + dt.timedelta(seconds=5 * 2 ** n.attempts)
                        metrics.inc("sh.notifications.retried", channel=n.channel)
        except Exception as e:
            log("sender.error", "ERROR", exception=type(e).__name__)
        time.sleep(2)


kit.background.append(sender_loop)


@r.post("/notifications", status_code=201)
def create(body: NotifyIn, user=Depends(require_role("doctor", "nurse", "receptionist", "admin", "lab_technician"))):
    with kit.session() as s:
        n = Notification(id=new_id("NT"), dedup_key=new_id("manual"), recipient_type=body.recipient_type, recipient=body.recipient,
                         channel=body.channel, template="manual", body=body.body, priority=body.priority)
        s.add(n)
        return row(n, "dedup_key")


@r.get("/notifications")
def list_all(recipient: str | None = None, status: str | None = None, user=Depends(require_role("admin", "receptionist"))):
    with kit.session() as s:
        stmt = select(Notification)
        if recipient:
            stmt = stmt.where(Notification.recipient == recipient)
        if status:
            stmt = stmt.where(Notification.status == status)
        return [row(n, "dedup_key") for n in s.scalars(stmt.order_by(Notification.created_at.desc()).limit(200))]


@r.get("/notifications/{nid}")
def get_one(nid: str, user=Depends(require_role("admin", "receptionist"))):
    with kit.session() as s:
        n = s.get(Notification, nid)
        if not n:
            raise not_found("notification")
        return row(n, "dedup_key")


@r.get("/inbox")
def inbox(user: User = Depends(current_user)):
    keys = [user.role]
    if user.patient_id:
        keys.append(user.patient_id)
    if user.doctor_id:
        keys.append(user.doctor_id)
    with kit.session() as s:
        items = s.scalars(select(Notification).where(Notification.recipient.in_(keys), Notification.status == "sent")
                          .order_by(Notification.sent_at.desc()).limit(50)).all()
        return [row(n, "dedup_key") for n in items]


@r.post("/inbox/read")
def mark_read(user: User = Depends(current_user)):
    keys = [k for k in (user.role, user.patient_id, user.doctor_id) if k]
    with kit.session() as s:
        for n in s.scalars(select(Notification).where(Notification.recipient.in_(keys), Notification.read.is_(False))):
            n.read = True
    return {"ok": True}


@r.get("/notifications-stats")
def stats(user=Depends(require_role("admin", "sre"))):
    with kit.session() as s:
        ns = s.scalars(select(Notification)).all()
        out: dict = {}
        for n in ns:
            out[n.status] = out.get(n.status, 0) + 1
        return out


# ---------- consumers ----------
@kit.on("AppointmentBooked")
def on_booked(s, env):
    d = env["data"]
    when = _local(d["slot"])
    pid = d["patient_id"]
    v = dict(appointment_id=d["appointment_id"], when=when.strftime("%d %b %Y %H:%M"))
    queue(s, env["event_id"], "appt_confirmed", "patient", pid, "sms", **v)
    queue(s, env["event_id"], "appt_confirmed", "patient", pid, "inapp", **v)
    now = dt.datetime.now()
    for tpl, delta in (("appt_reminder_24h", dt.timedelta(hours=24)), ("appt_reminder_2h", dt.timedelta(hours=2))):
        if when - delta > now:  # scheduled in local time, converted to UTC for the sender loop
            queue(s, d["appointment_id"], tpl, "patient", pid, "sms", send_at=utcnow() + (when - delta - now), **v)


@kit.on("AppointmentCancelled")
def on_cancelled(s, env):
    d = env["data"]
    queue(s, env["event_id"], "appt_cancelled", "patient", d["patient_id"], "sms",
          appointment_id=d["appointment_id"], when=_local(d["slot"]).strftime("%d %b %Y %H:%M"))
    for n in s.scalars(select(Notification).where(Notification.dedup_key.like(f"{d['appointment_id']}:appt_reminder%"),
                                                  Notification.status == "scheduled")):
        n.status = "cancelled"


@kit.on("AppointmentRescheduled")
def on_rescheduled(s, env):
    d = env["data"]
    queue(s, env["event_id"], "appt_rescheduled", "patient", d["patient_id"], "sms",
          appointment_id=d["appointment_id"], when=_local(d["slot"]).strftime("%d %b %Y %H:%M"))


@kit.on("PatientRegistered")
def on_registered(s, env):
    queue(s, env["event_id"], "welcome", "patient", env["data"]["patient_id"], "sms", patient_id=env["data"]["patient_id"])


@kit.on("LabResultReady")
def on_lab(s, env):
    d = env["data"]
    queue(s, env["event_id"], "lab_ready_doctor", "doctor", d.get("doctor_id") or "doctor", "inapp",
          order_id=d["order_id"], abn=" - ABNORMAL values flagged" if d.get("abnormal") else "")


@kit.on("CriticalLabValueDetected")
def on_critical(s, env):
    d = env["data"]
    for ch in ("inapp", "sms"):
        queue(s, env["event_id"], "critical_doctor", "doctor", d.get("doctor_id") or "doctor", ch, priority="urgent",
              test=d["test"], flag=d["flag"].replace("_", " "), order_id=d["order_id"])


@kit.on("StockBelowReorderLevel")
def on_stock(s, env):
    d = env["data"]
    queue(s, env["event_id"], "stock_low", "role", "pharmacist", "inapp", drug_name=d["drug_name"], level=d["level"],
          reorder_level=d["reorder_level"])


@kit.on("PatientAdmitted")
def on_admitted(s, env):
    d = env["data"]
    queue(s, env["event_id"], "admitted", "patient", d["patient_id"], "sms", admission_id=d["admission_id"], bed_id=d["bed_id"])


@kit.on("PatientDischarged")
def on_discharged(s, env):
    d = env["data"]
    queue(s, env["event_id"], "discharged", "patient", d["patient_id"], "sms", admission_id=d["admission_id"])
    queue(s, env["event_id"], "discharged", "patient", d["patient_id"], "inapp", admission_id=d["admission_id"])


@kit.on("InvoiceGenerated")
def on_invoice(s, env):
    d = env["data"]
    for ch in ("email", "inapp"):
        queue(s, env["event_id"], "invoice", "patient", d["patient_id"], ch, invoice_id=d["invoice_id"], amount=d["amount"])


@kit.on("PaymentReceived")
def on_payment(s, env):
    d = env["data"]
    queue(s, env["event_id"], "payment", "patient", d["patient_id"], "sms", invoice_id=d["invoice_id"], amount=d["amount"])


app = kit.create_app()
