"""Lab service: orders (from LabOrdered), samples, results with reference ranges, critical values.
Critical values raise CriticalLabValueDetected immediately; unacknowledged alerts become 'late'."""
import datetime as dt
import json
import time

from fastapi import Depends
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from common import config
from common.auth import ensure_patient_scope, require_role
from common.errors import AppError, not_found
from common.kit import ServiceKit, new_id, row, utcnow
from common.logging import log
from common.synthetic import LAB_TESTS
from common.telemetry import metrics

kit = ServiceKit("lab-service", "lab")
r = kit.router


class TestDef(kit.Base):
    __tablename__ = "test_catalog"
    code: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    group: Mapped[str] = mapped_column(String(30))
    unit: Mapped[str] = mapped_column(String(20))
    low: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    crit_low: Mapped[float] = mapped_column(Float)
    crit_high: Mapped[float] = mapped_column(Float)
    price: Mapped[float] = mapped_column(Float)


class Order(kit.Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(16), index=True)
    encounter_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    doctor_id: Mapped[str | None] = mapped_column(String(10), nullable=True)
    tests_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="ordered")
    ordered_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    sample_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    resulted_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class Result(kit.Base):
    __tablename__ = "results"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(16), index=True)
    patient_id: Mapped[str] = mapped_column(String(16), index=True)
    test_code: Mapped[str] = mapped_column(String(10))
    test_name: Mapped[str] = mapped_column(String(60))
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(20))
    ref_range: Mapped[str] = mapped_column(String(40))
    flag: Mapped[str] = mapped_column(String(16))
    entered_by: Mapped[str] = mapped_column(String(64))
    entered_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    released: Mapped[bool] = mapped_column(Boolean, default=False)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)


class CriticalAlert(kit.Base):
    __tablename__ = "critical_alerts"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(16))
    result_id: Mapped[str] = mapped_column(String(16))
    patient_id: Mapped[str] = mapped_column(String(16))
    doctor_id: Mapped[str | None] = mapped_column(String(10), nullable=True)
    test_name: Mapped[str] = mapped_column(String(60))
    flag: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="sent")
    raised_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    ack_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    ack_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ack_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)


def flag_value(t: TestDef, v: float) -> str:
    """Reference-range flagging (unit tested)."""
    if v <= t.crit_low and t.crit_low > 0:
        return "critical_low"
    if v >= t.crit_high:
        return "critical_high"
    if v < t.low:
        return "low"
    if v > t.high:
        return "high"
    return "normal"


class ResultItem(BaseModel):
    test_code: str
    value: float


class ResultsIn(BaseModel):
    results: list[ResultItem] = Field(min_length=1)


class ReleaseIn(BaseModel):
    explanation: str = Field(min_length=1, max_length=4000)


@r.get("/lab/catalog")
def catalog():
    with kit.session() as s:
        return [row(t) for t in s.scalars(select(TestDef))]


@r.get("/lab/orders")
def orders(status: str | None = None, patient_id: str | None = None,
           user=Depends(require_role("lab_technician", "doctor", "nurse", "admin"))):
    with kit.session() as s:
        stmt = select(Order)
        if status:
            stmt = stmt.where(Order.status.in_(status.split(",")))
        if patient_id:
            stmt = stmt.where(Order.patient_id == patient_id)
        return [row(o) for o in s.scalars(stmt.order_by(Order.ordered_at.desc()).limit(200))]


@r.get("/lab/orders/{oid}")
def order(oid: str, user=Depends(require_role("lab_technician", "doctor", "nurse", "admin"))):
    with kit.session() as s:
        o = s.get(Order, oid)
        if not o:
            raise not_found("order")
        kit.audit(s, user, "laborder.read", f"laborder/{oid}", o.patient_id)
        return dict(row(o), results=[row(x) for x in s.scalars(select(Result).where(Result.order_id == oid))])


@r.post("/lab/orders/{oid}/sample")
def collect_sample(oid: str, user=Depends(require_role("lab_technician", "nurse"))):
    with kit.session() as s:
        o = s.get(Order, oid)
        if not o:
            raise not_found("order")
        o.status, o.sample_at = "sample_collected", utcnow()
        return row(o)


@r.post("/lab/orders/{oid}/results")
def enter_results(oid: str, body: ResultsIn, user=Depends(require_role("lab_technician"))):
    with kit.session() as s:
        o = s.get(Order, oid)
        if not o:
            raise not_found("order")
        if o.status == "resulted":
            raise AppError("INVALID_STATE", "Results already entered", 409)
        tests = {t.code: t for t in s.scalars(select(TestDef))}
        out, abnormal, priced = [], False, []
        for item in body.results:
            t = tests.get(item.test_code)
            if not t:
                raise AppError("VALIDATION_ERROR", f"Unknown test {item.test_code}", 422)
            f = flag_value(t, item.value)
            res = Result(id=new_id("R"), order_id=oid, patient_id=o.patient_id, test_code=t.code, test_name=t.name,
                         value=item.value, unit=t.unit, ref_range=f"{t.low}-{t.high}", flag=f, entered_by=user.sub)
            s.add(res)
            out.append(res)
            priced.append({"code": t.code, "name": t.name, "price": t.price})
            abnormal |= f != "normal"
            if f.startswith("critical"):
                a = CriticalAlert(id=new_id("CA"), order_id=oid, result_id=res.id, patient_id=o.patient_id,
                                  doctor_id=o.doctor_id, test_name=t.name, flag=f)
                s.add(a)
                kit.publish(s, "CriticalLabValueDetected", {"order_id": oid, "alert_id": a.id, "result_id": res.id,
                                                            "test": t.name, "value": item.value, "unit": t.unit, "flag": f,
                                                            "doctor_id": o.doctor_id}, patient_id=o.patient_id)
                metrics.inc("sh.lab.critical_alerts", status="sent")
                log("lab.critical_value", "WARNING", order_id=oid, test_group=t.group, patient_ref=None)
        o.status, o.resulted_at = "resulted", utcnow()
        metrics.observe("sh.lab.turnaround_ms", (o.resulted_at - o.ordered_at).total_seconds() * 1000,
                        test_group=tests[body.results[0].test_code].group)
        kit.publish(s, "LabResultReady", {"order_id": oid, "result_ref": f"lab/{oid}", "abnormal": abnormal,
                                          "encounter_id": o.encounter_id, "doctor_id": o.doctor_id, "tests": priced},
                    patient_id=o.patient_id)
        kit.audit(s, user, "labresult.create", f"laborder/{oid}", o.patient_id)
        return {"order": row(o), "results": [row(x) for x in out], "abnormal": abnormal}


@r.get("/lab/results")
def results(patient_id: str, user=Depends(require_role("patient", "doctor", "nurse", "lab_technician"))):
    ensure_patient_scope(user, patient_id)
    with kit.session() as s:
        stmt = select(Result).where(Result.patient_id == patient_id)
        if user.role == "patient":
            stmt = stmt.where(Result.released.is_(True))  # patients see released results only
        kit.audit(s, user, "labresult.read", f"patient/{patient_id}/results", patient_id)
        return [row(x) for x in s.scalars(stmt.order_by(Result.entered_at.desc()))]


@r.get("/lab/results/{rid}")
def result(rid: str, user=Depends(require_role("doctor", "nurse", "lab_technician"))):
    with kit.session() as s:
        x = s.get(Result, rid)
        if not x:
            raise not_found("result")
        kit.audit(s, user, "labresult.read", f"result/{rid}", x.patient_id)
        return row(x)


@r.post("/lab/results/{rid}/release")
def release(rid: str, body: ReleaseIn, user=Depends(require_role("doctor"))):
    """Patient-facing explanation is released only after doctor approval (L2)."""
    with kit.session() as s:
        x = s.get(Result, rid)
        if not x:
            raise not_found("result")
        for other in s.scalars(select(Result).where(Result.order_id == x.order_id)):
            other.released = True
        x.explanation = body.explanation
        kit.audit(s, user, "labresult.release", f"result/{rid}", x.patient_id)
        return row(x)


@r.get("/lab/critical-alerts")
def critical_alerts(status: str | None = None, user=Depends(require_role("doctor", "lab_technician", "admin", "nurse"))):
    with kit.session() as s:
        stmt = select(CriticalAlert)
        if status:
            stmt = stmt.where(CriticalAlert.status.in_(status.split(",")))
        if user.role == "doctor" and user.doctor_id:
            stmt = stmt.where((CriticalAlert.doctor_id == user.doctor_id) | (CriticalAlert.doctor_id.is_(None)))
        return [row(a) for a in s.scalars(stmt.order_by(CriticalAlert.raised_at.desc()).limit(100))]


@r.post("/lab/critical-alerts/{aid}/ack")
def ack(aid: str, user=Depends(require_role("doctor"))):
    with kit.session() as s:
        a = s.get(CriticalAlert, aid)
        if not a:
            raise not_found("alert")
        if a.status != "acknowledged":
            a.ack_at, a.ack_by = utcnow(), user.sub
            a.ack_seconds = int((a.ack_at - a.raised_at).total_seconds())
            late = a.status == "late"
            a.status = "acknowledged"
            metrics.inc("sh.lab.critical_alerts", status="acknowledged")
            metrics.observe("sh.lab.critical_ack_ms", a.ack_seconds * 1000)
            kit.audit(s, user, "critical.ack", f"alert/{aid}", a.patient_id, purpose="late" if late else "in_time")
        return row(a)


@r.get("/lab/stats")
def stats(user=Depends(require_role("admin", "lab_technician", "doctor"))):
    with kit.session() as s:
        done = s.scalars(select(Order).where(Order.resulted_at.is_not(None))).all()
        tat = [(o.resulted_at - o.ordered_at).total_seconds() / 60 for o in done]
        return {"pending": len(s.scalars(select(Order).where(Order.status != "resulted")).all()), "resulted": len(done),
                "avg_turnaround_min": round(sum(tat) / len(tat), 1) if tat else 0,
                "critical_open": len(s.scalars(select(CriticalAlert).where(CriticalAlert.status != "acknowledged")).all())}


@kit.on("LabOrdered")
def on_ordered(s, env):
    d = env["data"]
    if not s.get(Order, d["order_id"]):
        if not isinstance(d["tests"], list):
            raise ValueError("tests must be a list")
        s.add(Order(id=d["order_id"], patient_id=d["patient_id"], encounter_id=d.get("encounter_id"),
                    doctor_id=d.get("doctor_id"), tests_json=json.dumps(d["tests"])))


def late_checker():
    """Marks critical alerts not acknowledged within the target time as late (feeds the Sev 1 alert)."""
    while True:
        try:
            with kit.session() as s:
                cutoff = utcnow() - dt.timedelta(seconds=config.CRITICAL_ACK_TARGET_SEC)
                for a in s.scalars(select(CriticalAlert).where(CriticalAlert.status == "sent", CriticalAlert.raised_at < cutoff)):
                    a.status = "late"
                    metrics.inc("sh.lab.critical_alerts", status="late")
                    log("critical.alert.late", "CRITICAL", error_code="CRITICAL_ALERT_LATE", alert_id=a.id)
        except Exception as e:
            log("late_checker.error", "ERROR", exception=type(e).__name__)
        time.sleep(15)


kit.background.append(late_checker)


def seed(s):
    if s.scalar(select(TestDef).limit(1)):
        return
    for code, name, group, unit, lo, hi, clo, chi, price in LAB_TESTS:
        s.add(TestDef(code=code, name=name, group=group, unit=unit, low=lo, high=hi, crit_low=clo, crit_high=chi, price=price))


app = kit.create_app(seed)
