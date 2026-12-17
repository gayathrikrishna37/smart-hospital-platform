"""Clinical Records (EMR): encounters, vitals, notes (with amendment history), allergies, lab orders,
prescriptions and AI summary drafts (saved only after doctor approval). Every access is audited."""
import datetime as dt
import json

from fastapi import Depends
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, Float, Integer, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from common.auth import User, ensure_patient_scope, require_role
from common.errors import AppError, not_found
from common.kit import ServiceKit, new_id, row, utcnow
from common.synthetic import ALLERGIES, LAB_TESTS
from common.telemetry import metrics

kit = ServiceKit("emr-service", "emr")
r = kit.router
READERS = ("doctor", "nurse", "admin")
TEST_NAMES = {t[0]: t[1] for t in LAB_TESTS}


class Encounter(kit.Base):
    __tablename__ = "encounters"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(16), index=True)
    appointment_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    doctor_id: Mapped[str | None] = mapped_column(String(10), nullable=True)
    department_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    kind: Mapped[str] = mapped_column(String(10), default="opd")
    status: Mapped[str] = mapped_column(String(12), default="open")
    complaints: Mapped[str] = mapped_column(Text, default="")
    diagnosis: Mapped[str] = mapped_column(Text, default="")
    plan: Mapped[str] = mapped_column(Text, default="")
    triage_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    fee: Mapped[float | None] = mapped_column(Float, nullable=True)
    admission_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    opened_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    closed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class Vitals(kit.Base):
    __tablename__ = "vitals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    encounter_id: Mapped[str] = mapped_column(String(16), index=True)
    temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    pulse: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bp_sys: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bp_dia: Mapped[int | None] = mapped_column(Integer, nullable=True)
    spo2: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resp_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recorded_by: Mapped[str] = mapped_column(String(64))
    recorded_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class Note(kit.Base):
    __tablename__ = "notes"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    encounter_id: Mapped[str] = mapped_column(String(16), index=True)
    text: Mapped[str] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1)
    supersedes: Mapped[str | None] = mapped_column(String(16), nullable=True)
    current: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class Allergy(kit.Base):
    __tablename__ = "allergies"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(String(16), index=True)
    substance: Mapped[str] = mapped_column(String(80))
    reaction: Mapped[str] = mapped_column(String(120))
    severity: Mapped[str] = mapped_column(String(12))


class LabOrder(kit.Base):
    __tablename__ = "lab_orders"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    encounter_id: Mapped[str] = mapped_column(String(16), index=True)
    patient_id: Mapped[str] = mapped_column(String(16), index=True)
    tests_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="ordered")
    abnormal: Mapped[bool] = mapped_column(default=False)
    result_ref: Mapped[str | None] = mapped_column(String(40), nullable=True)
    ordered_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class Prescription(kit.Base):
    __tablename__ = "prescriptions"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    encounter_id: Mapped[str] = mapped_column(String(16), index=True)
    patient_id: Mapped[str] = mapped_column(String(16), index=True)
    doctor_id: Mapped[str | None] = mapped_column(String(10), nullable=True)
    items_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="issued")
    issued_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class Summary(kit.Base):
    __tablename__ = "summaries"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    encounter_id: Mapped[str] = mapped_column(String(16), index=True)
    patient_id: Mapped[str] = mapped_column(String(16), index=True)
    kind: Mapped[str] = mapped_column(String(12))
    text: Mapped[str] = mapped_column(Text)
    sources_json: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(12), default="approved")
    ai_generated: Mapped[bool] = mapped_column(default=True)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


# ---------- schemas ----------
class EncounterIn(BaseModel):
    patient_id: str
    appointment_id: str | None = None
    department_id: str | None = None
    complaints: str = ""
    kind: str = "opd"


class EncounterUpdate(BaseModel):
    complaints: str | None = None
    diagnosis: str | None = None
    plan: str | None = None
    triage: dict | None = None


class VitalsIn(BaseModel):
    temp_c: float | None = Field(default=None, ge=30, le=45)
    pulse: int | None = Field(default=None, ge=20, le=250)
    bp_sys: int | None = Field(default=None, ge=50, le=260)
    bp_dia: int | None = Field(default=None, ge=30, le=160)
    spo2: int | None = Field(default=None, ge=50, le=100)
    resp_rate: int | None = Field(default=None, ge=4, le=60)


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


class OrderIn(BaseModel):
    tests: list[str] = Field(min_length=1)


class RxItem(BaseModel):
    drug_id: str
    name: str
    dose: str
    frequency: str = "1-0-1"
    days: int = Field(default=5, ge=1, le=90)
    qty: int = Field(default=10, ge=1, le=500)


class RxIn(BaseModel):
    encounter_id: str
    items: list[RxItem] = Field(min_length=1)


class AllergyIn(BaseModel):
    substance: str
    reaction: str = ""
    severity: str = "moderate"


class SummaryIn(BaseModel):
    encounter_id: str
    kind: str = Field(pattern="^(encounter|discharge)$")
    text: str
    sources: list = []
    approved_by: str | None = None


# ---------- helpers ----------
def _enc(s, eid, user: User) -> Encounter:
    e = s.get(Encounter, eid)
    if not e:
        raise not_found("encounter")
    ensure_patient_scope(user, e.patient_id, f"encounter/{eid}")
    return e


def _full(s, e: Encounter) -> dict:
    d = row(e)
    d["vitals"] = [row(v) for v in s.scalars(select(Vitals).where(Vitals.encounter_id == e.id).order_by(Vitals.id))]
    d["notes"] = [row(n) for n in s.scalars(select(Note).where(Note.encounter_id == e.id).order_by(Note.created_at))]
    d["orders"] = [row(o) for o in s.scalars(select(LabOrder).where(LabOrder.encounter_id == e.id))]
    d["prescriptions"] = [row(p) for p in s.scalars(select(Prescription).where(Prescription.encounter_id == e.id))]
    d["summaries"] = [row(x) for x in s.scalars(select(Summary).where(Summary.encounter_id == e.id))]
    d["allergies"] = [row(a) for a in s.scalars(select(Allergy).where(Allergy.patient_id == e.patient_id))]
    return d


# ---------- routes ----------
@r.post("/encounters", status_code=201)
def open_encounter(body: EncounterIn, user=Depends(require_role("doctor", "nurse"))):
    with kit.session() as s:
        e = Encounter(id=new_id("E"), patient_id=body.patient_id, appointment_id=body.appointment_id,
                      doctor_id=user.doctor_id, department_id=body.department_id, complaints=body.complaints, kind=body.kind)
        s.add(e)
        kit.audit(s, user, "encounter.create", f"encounter/{e.id}", e.patient_id)
        return row(e)


@r.get("/encounters")
def list_encounters(status: str | None = None, patient_id: str | None = None, doctor_id: str | None = None,
                    user=Depends(require_role(*READERS, "patient"))):
    if user.role == "patient":
        patient_id = user.patient_id
    with kit.session() as s:
        stmt = select(Encounter)
        if status:
            stmt = stmt.where(Encounter.status == status)
        if patient_id:
            stmt = stmt.where(Encounter.patient_id == patient_id)
        if doctor_id:
            stmt = stmt.where(Encounter.doctor_id == doctor_id)
        items = s.scalars(stmt.order_by(Encounter.opened_at.desc()).limit(100)).all()
        kit.audit(s, user, "encounter.list", "encounters", patient_id)
        if user.role == "patient":  # patients see a summary only
            return [{k: v for k, v in row(e).items() if k in ("id", "status", "department_id", "opened_at", "closed_at", "kind")} for e in items]
        allergy_pids = set(s.scalars(select(Allergy.patient_id)))
        return [dict(row(e), has_allergies=e.patient_id in allergy_pids) for e in items]


@r.get("/encounters/{eid}")
def get_encounter(eid: str, user=Depends(require_role(*READERS))):
    with kit.session() as s:
        e = _enc(s, eid, user)
        kit.audit(s, user, "encounter.read", f"encounter/{eid}", e.patient_id, purpose="treatment")
        return _full(s, e)


@r.put("/encounters/{eid}")
def update_encounter(eid: str, body: EncounterUpdate, user=Depends(require_role("doctor", "nurse"))):
    with kit.session() as s:
        e = _enc(s, eid, user)
        if e.status != "open":
            raise AppError("INVALID_STATE", "Encounter is closed", 409)
        if user.role == "nurse" and (body.diagnosis or body.plan):
            raise AppError("AUTH_FORBIDDEN", "Nurses cannot record diagnosis or plan", 403)
        for k in ("complaints", "diagnosis", "plan"):
            v = getattr(body, k)
            if v is not None:
                setattr(e, k, v)
        if body.triage is not None:
            e.triage_json = json.dumps(body.triage)
        if user.role == "doctor" and not e.doctor_id:
            e.doctor_id = user.doctor_id
        kit.audit(s, user, "encounter.update", f"encounter/{eid}", e.patient_id)
        return _full(s, e)


@r.post("/encounters/{eid}/vitals", status_code=201)
def add_vitals(eid: str, body: VitalsIn, user=Depends(require_role("doctor", "nurse"))):
    with kit.session() as s:
        e = _enc(s, eid, user)
        v = Vitals(encounter_id=eid, recorded_by=user.sub, **body.model_dump())
        s.add(v)
        kit.audit(s, user, "vitals.create", f"encounter/{eid}", e.patient_id)
        s.flush()
        return row(v)


@r.post("/encounters/{eid}/notes", status_code=201)
def add_note(eid: str, body: NoteIn, user=Depends(require_role("doctor", "nurse"))):
    with kit.session() as s:
        e = _enc(s, eid, user)
        n = Note(id=new_id("N"), encounter_id=eid, text=body.text, author=user.name or user.sub)
        s.add(n)
        kit.audit(s, user, "note.create", f"encounter/{eid}", e.patient_id)
        return row(n)


@r.put("/notes/{nid}")
def amend_note(nid: str, body: NoteIn, user=Depends(require_role("doctor", "nurse"))):
    """Amendments keep history: the old version is kept and marked superseded."""
    with kit.session() as s:
        old = s.get(Note, nid)
        if not old:
            raise not_found("note")
        old.current = False
        n = Note(id=new_id("N"), encounter_id=old.encounter_id, text=body.text, author=user.name or user.sub,
                 version=old.version + 1, supersedes=old.id)
        s.add(n)
        e = s.get(Encounter, old.encounter_id)
        kit.audit(s, user, "note.amend", f"note/{nid}", e.patient_id if e else None)
        return row(n)


@r.post("/encounters/{eid}/orders", status_code=201)
def order_labs(eid: str, body: OrderIn, user=Depends(require_role("doctor"))):
    bad = [t for t in body.tests if t not in TEST_NAMES]
    if bad:
        raise AppError("VALIDATION_ERROR", f"Unknown tests: {', '.join(bad)}", 422)
    with kit.session() as s:
        e = _enc(s, eid, user)
        o = LabOrder(id=new_id("LO"), encounter_id=eid, patient_id=e.patient_id, tests_json=json.dumps(body.tests))
        s.add(o)
        kit.publish(s, "LabOrdered", {"order_id": o.id, "encounter_id": eid, "tests": body.tests,
                                      "doctor_id": user.doctor_id or e.doctor_id}, patient_id=e.patient_id)
        kit.audit(s, user, "laborder.create", f"laborder/{o.id}", e.patient_id)
        return row(o)


@r.post("/prescriptions", status_code=201)
def prescribe(body: RxIn, user=Depends(require_role("doctor"))):
    with kit.session() as s:
        e = _enc(s, body.encounter_id, user)
        items = [i.model_dump() for i in body.items]
        p = Prescription(id=new_id("RX"), encounter_id=e.id, patient_id=e.patient_id, doctor_id=user.doctor_id,
                         items_json=json.dumps(items))
        s.add(p)
        kit.publish(s, "PrescriptionIssued", {"prescription_id": p.id, "encounter_id": e.id, "doctor_id": user.doctor_id,
                                              "items": items}, patient_id=e.patient_id)
        kit.audit(s, user, "prescription.create", f"prescription/{p.id}", e.patient_id)
        metrics.inc("sh.prescriptions.issued")
        return row(p)


@r.get("/prescriptions/{rid}")
def get_prescription(rid: str, user=Depends(require_role("doctor", "nurse", "pharmacist", "admin"))):
    with kit.session() as s:
        p = s.get(Prescription, rid)
        if not p:
            raise not_found("prescription")
        kit.audit(s, user, "prescription.read", f"prescription/{rid}", p.patient_id)
        return row(p)


@r.post("/encounters/{eid}/close")
def close_encounter(eid: str, user=Depends(require_role("doctor"))):
    with kit.session() as s:
        e = _enc(s, eid, user)
        if e.status != "open":
            raise AppError("INVALID_STATE", "Encounter already closed", 409)
        e.status, e.closed_at = "closed", utcnow()
        services = ["consultation"] + (["lab"] if s.scalar(select(LabOrder).where(LabOrder.encounter_id == eid).limit(1)) else [])
        kit.publish(s, "EncounterClosed", {"encounter_id": eid, "services": services, "department_id": e.department_id,
                                           "doctor_id": e.doctor_id, "fee": e.fee or 500, "kind": e.kind}, patient_id=e.patient_id)
        kit.audit(s, user, "encounter.close", f"encounter/{eid}", e.patient_id)
        return row(e)


@r.get("/patients/{pid}/allergies")
def get_allergies(pid: str, user=Depends(require_role("doctor", "nurse", "pharmacist", "patient"))):
    ensure_patient_scope(user, pid)
    with kit.session() as s:
        kit.audit(s, user, "allergy.read", f"patient/{pid}/allergies", pid)
        return [row(a) for a in s.scalars(select(Allergy).where(Allergy.patient_id == pid))]


@r.post("/patients/{pid}/allergies", status_code=201)
def add_allergy(pid: str, body: AllergyIn, user=Depends(require_role("doctor", "nurse"))):
    with kit.session() as s:
        a = Allergy(patient_id=pid, **body.model_dump())
        s.add(a)
        kit.audit(s, user, "allergy.create", f"patient/{pid}/allergies", pid)
        s.flush()
        return row(a)


@r.get("/patients/{pid}/history")
def history(pid: str, user=Depends(require_role("doctor", "nurse", "patient"))):
    ensure_patient_scope(user, pid)
    with kit.session() as s:
        encs = s.scalars(select(Encounter).where(Encounter.patient_id == pid).order_by(Encounter.opened_at.desc())).all()
        kit.audit(s, user, "history.read", f"patient/{pid}/history", pid)
        if user.role == "patient":
            return {"summaries": [row(x) for x in s.scalars(select(Summary).where(Summary.patient_id == pid, Summary.status == "approved"))],
                    "prescriptions": [row(p) for p in s.scalars(select(Prescription).where(Prescription.patient_id == pid))],
                    "allergies": [row(a) for a in s.scalars(select(Allergy).where(Allergy.patient_id == pid))]}
        return {"encounters": [_full(s, e) for e in encs[:10]],
                "allergies": [row(a) for a in s.scalars(select(Allergy).where(Allergy.patient_id == pid))]}


@r.post("/summaries", status_code=201)
def save_summary(body: SummaryIn, user=Depends(require_role("doctor"))):
    """Called after a doctor approves an AI draft (via the approval queue)."""
    with kit.session() as s:
        e = s.get(Encounter, body.encounter_id)
        if not e:
            raise not_found("encounter")
        x = Summary(id=new_id("SUM"), encounter_id=e.id, patient_id=e.patient_id, kind=body.kind, text=body.text,
                    sources_json=json.dumps(body.sources), approved_by=body.approved_by or user.sub)
        s.add(x)
        kit.audit(s, user, "summary.approve", f"summary/{x.id}", e.patient_id)
        return row(x)


# ---------- event consumers ----------
@kit.on("PatientCheckedIn")
def on_checkin(s, env):
    d = env["data"]
    if s.scalar(select(Encounter).where(Encounter.appointment_id == d["appointment_id"])):
        return
    s.add(Encounter(id=new_id("E"), patient_id=d["patient_id"], appointment_id=d["appointment_id"],
                    doctor_id=d.get("doctor_id") or None, department_id=d.get("department_id"), fee=d.get("fee")))


@kit.on("LabResultReady")
def on_result(s, env):
    d = env["data"]
    o = s.get(LabOrder, d["order_id"])
    if o:
        o.status, o.abnormal, o.result_ref = "resulted", bool(d.get("abnormal")), d.get("result_ref")


@kit.on("MedicationDispensed")
def on_dispensed(s, env):
    p = s.get(Prescription, env["data"]["prescription_id"])
    if p:
        p.status = "dispensed"


@kit.on("PatientAdmitted")
def on_admitted(s, env):
    d = env["data"]
    s.add(Encounter(id=new_id("E"), patient_id=d["patient_id"], kind="ipd", admission_id=d["admission_id"],
                    department_id=d.get("department_id"), doctor_id=d.get("doctor_id"), complaints=d.get("reason", "")))


@kit.on("PatientDischarged")
def on_discharged(s, env):
    d = env["data"]
    e = s.scalar(select(Encounter).where(Encounter.admission_id == d["admission_id"]))
    if e and e.status == "open":
        e.status, e.closed_at = "closed", utcnow()


@kit.on("PatientRegistered")
def on_registered(s, env):
    pass  # EMR shell is created lazily on first encounter


def seed(s):
    if s.scalar(select(Allergy).limit(1)):
        return
    for pid, items in ALLERGIES.items():
        for sub, rx, sev in items:
            s.add(Allergy(patient_id=pid, substance=sub, reaction=rx, severity=sev))
    # a past, closed encounter so history views are not empty
    e = Encounter(id="E-SEED01", patient_id="P-1001", doctor_id="D-01", department_id="general-medicine", status="closed",
                  complaints="Seasonal cough for 5 days", diagnosis="Upper respiratory tract infection (resolved)",
                  plan="Steam inhalation, fluids, review if fever", opened_at=utcnow() - dt.timedelta(days=40),
                  closed_at=utcnow() - dt.timedelta(days=40))
    s.add(e)
    s.add(Summary(id="SUM-SEED01", encounter_id=e.id, patient_id="P-1001", kind="encounter", ai_generated=True,
                  approved_by="doctor", text="Visit for cough of 5 days. Vitals normal. Advised supportive care. Follow up if fever develops.",
                  sources_json=json.dumps(["encounter/E-SEED01"])))


app = kit.create_app(seed)
