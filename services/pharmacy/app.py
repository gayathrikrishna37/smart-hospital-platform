"""Pharmacy and Inventory: verification queue (from PrescriptionIssued), approve/override with reason,
dispense, stock and reorder levels."""
import datetime as dt
import json

from fastapi import Depends
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, Float, Integer, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from common.auth import require_role
from common.errors import AppError, not_found
from common.kit import ServiceKit, new_id, row, utcnow
from common.synthetic import DRUGS
from common.telemetry import metrics

kit = ServiceKit("pharmacy-service", "pharmacy")
r = kit.router


class Drug(kit.Base):
    __tablename__ = "drugs"
    id: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    generic: Mapped[str] = mapped_column(String(80))
    category: Mapped[str] = mapped_column(String(30))
    drug_class: Mapped[str] = mapped_column(String(30))
    unit_price: Mapped[float] = mapped_column(Float)
    stock: Mapped[int] = mapped_column(Integer)
    reorder_level: Mapped[int] = mapped_column(Integer)
    strength_mg: Mapped[float] = mapped_column(Float, default=0)
    max_daily_mg: Mapped[float] = mapped_column(Float, default=0)


class QueueItem(kit.Base):
    __tablename__ = "rx_queue"
    prescription_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(16), index=True)
    encounter_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    doctor_id: Mapped[str | None] = mapped_column(String(10), nullable=True)
    items_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    safety_status: Mapped[str] = mapped_column(String(16), default="unchecked")
    warnings_json: Mapped[str] = mapped_column(Text, default="[]")
    decision: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    verified_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    received_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    dispensed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class DispenseRec(kit.Base):
    __tablename__ = "dispenses"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    prescription_id: Mapped[str] = mapped_column(String(16))
    items_json: Mapped[str] = mapped_column(Text)
    total: Mapped[float] = mapped_column(Float)
    by: Mapped[str] = mapped_column(String(64))
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class VerifyIn(BaseModel):
    decision: str = Field(pattern="^(approve|override|reject)$")
    reason: str | None = Field(default=None, max_length=300)


class DispenseIn(BaseModel):
    prescription_id: str


class WarningsIn(BaseModel):
    safety_status: str
    warnings: list


class RestockIn(BaseModel):
    quantity: int = Field(ge=1, le=100000)


def stock_after(drug: Drug, qty: int) -> tuple[int, bool]:
    """Stock rule (unit tested): returns new level and whether it crossed the reorder level."""
    new = drug.stock - qty
    if new < 0:
        raise AppError("OUT_OF_STOCK", f"Insufficient stock for {drug.name}", 409)
    return new, (drug.stock > drug.reorder_level >= new) or (new <= drug.reorder_level and drug.stock <= drug.reorder_level and qty > 0)


@r.get("/drugs")
def drugs(q: str = "", user=Depends(require_role("doctor", "pharmacist", "admin", "nurse"))):
    with kit.session() as s:
        items = s.scalars(select(Drug).order_by(Drug.name)).all()
        return [row(d) for d in items if q.lower() in d.name.lower() or q.lower() in d.generic.lower()]


@r.get("/drugs/{did}")
def drug(did: str, user=Depends(require_role("doctor", "pharmacist", "admin", "nurse"))):
    with kit.session() as s:
        d = s.get(Drug, did)
        if not d:
            raise not_found("drug")
        return row(d)


@r.get("/stock")
def stock(user=Depends(require_role("pharmacist", "admin", "doctor"))):
    with kit.session() as s:
        return [dict(row(d), low=d.stock <= d.reorder_level) for d in s.scalars(select(Drug).order_by(Drug.stock))]


@r.post("/stock/{did}/restock")
def restock(did: str, body: RestockIn, user=Depends(require_role("pharmacist", "admin"))):
    with kit.session() as s:
        d = s.get(Drug, did)
        if not d:
            raise not_found("drug")
        d.stock += body.quantity
        kit.audit(s, user, "stock.restock", f"drug/{did}")
        return row(d)


@r.get("/pharmacy/queue")
def queue(status: str | None = None, user=Depends(require_role("pharmacist", "admin"))):
    with kit.session() as s:
        stmt = select(QueueItem)
        if status:
            stmt = stmt.where(QueueItem.status.in_(status.split(",")))
        return [row(q) for q in s.scalars(stmt.order_by(QueueItem.received_at.desc()).limit(200))]


@r.get("/pharmacy/queue/{pid}")
def queue_item(pid: str, user=Depends(require_role("pharmacist", "admin", "doctor"))):
    with kit.session() as s:
        q = s.get(QueueItem, pid)
        if not q:
            raise not_found("prescription")
        kit.audit(s, user, "prescription.read", f"prescription/{pid}", q.patient_id)
        return row(q)


@r.put("/pharmacy/queue/{pid}/warnings")
def set_warnings(pid: str, body: WarningsIn, user=Depends(require_role("pharmacist"))):
    with kit.session() as s:
        q = s.get(QueueItem, pid)
        if not q:
            raise not_found("prescription")
        q.safety_status, q.warnings_json = body.safety_status, json.dumps(body.warnings)
        return row(q)


@r.post("/pharmacy/queue/{pid}/verify")
def verify(pid: str, body: VerifyIn, user=Depends(require_role("pharmacist"))):
    if body.decision in ("override", "reject") and not (body.reason and body.reason.strip()):
        raise AppError("VALIDATION_ERROR", "A reason is required to override or reject", 422)
    with kit.session() as s:
        q = s.get(QueueItem, pid)
        if not q:
            raise not_found("prescription")
        q.decision, q.reason, q.verified_by = body.decision, body.reason, user.sub
        q.status = "rejected" if body.decision == "reject" else "verified"
        metrics.inc("sh.agent.approvals", agent="pharmacy_safety",
                    outcome="approved" if body.decision == "approve" else ("rejected" if body.decision == "reject" else "overridden"))
        kit.audit(s, user, f"prescription.{body.decision}", f"prescription/{pid}", q.patient_id, purpose=(body.reason or "")[:60])
        return row(q)


@r.post("/dispense")
def dispense(body: DispenseIn, user=Depends(require_role("pharmacist"))):
    with kit.session() as s:
        q = s.get(QueueItem, body.prescription_id)
        if not q:
            raise not_found("prescription")
        if q.status != "verified":
            raise AppError("INVALID_STATE", "Prescription must be verified before dispensing", 409)
        items, total = [], 0.0
        for it in json.loads(q.items_json):
            d = s.get(Drug, it["drug_id"])
            if not d:
                raise AppError("VALIDATION_ERROR", f"Unknown drug {it['drug_id']}", 422)
            qty = int(it.get("qty", 10))
            new, crossed = stock_after(d, qty)
            d.stock = new
            if new <= d.reorder_level:
                kit.publish(s, "StockBelowReorderLevel", {"drug_id": d.id, "drug_name": d.name, "level": new,
                                                          "reorder_level": d.reorder_level})
                metrics.inc("sh.pharmacy.stock_low", category=d.category)
            amt = round(qty * d.unit_price, 2)
            total += amt
            items.append({"drug_id": d.id, "name": d.name, "qty": qty, "unit_price": d.unit_price, "amount": amt})
        q.status, q.dispensed_at = "dispensed", utcnow()
        s.add(DispenseRec(id=new_id("DSP"), prescription_id=q.prescription_id, items_json=json.dumps(items), total=total, by=user.sub))
        kit.publish(s, "MedicationDispensed", {"prescription_id": q.prescription_id, "encounter_id": q.encounter_id,
                                               "items": items, "total": round(total, 2)}, patient_id=q.patient_id)
        kit.audit(s, user, "prescription.dispense", f"prescription/{q.prescription_id}", q.patient_id)
        return row(q)


@r.get("/pharmacy/stats")
def stats(user=Depends(require_role("admin", "pharmacist"))):
    with kit.session() as s:
        qs = s.scalars(select(QueueItem)).all()
        low = s.scalars(select(Drug).where(Drug.stock <= Drug.reorder_level)).all()
        return {"pending": sum(q.status == "pending" for q in qs), "verified": sum(q.status == "verified" for q in qs),
                "dispensed": sum(q.status == "dispensed" for q in qs), "low_stock": [row(d) for d in low]}


@kit.on("PrescriptionIssued")
def on_rx(s, env):
    d = env["data"]
    if not s.get(QueueItem, d["prescription_id"]):
        s.add(QueueItem(prescription_id=d["prescription_id"], patient_id=d["patient_id"], encounter_id=d.get("encounter_id"),
                        doctor_id=d.get("doctor_id"), items_json=json.dumps(d["items"])))


def seed(s):
    if s.scalar(select(Drug).limit(1)):
        return
    for did, name, gen, cat, cls, price, stock_, reorder, strength, maxd in DRUGS:
        s.add(Drug(id=did, name=name, generic=gen, category=cat, drug_class=cls, unit_price=price, stock=stock_,
                   reorder_level=reorder, strength_mg=strength, max_daily_mg=maxd))


app = kit.create_app(seed)
