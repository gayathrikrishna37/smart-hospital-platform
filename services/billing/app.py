"""Billing and Insurance: charges collected from events, itemised invoices (PDF), payments,
claim pre-check and a mock insurer."""
import datetime as dt
import json

from fastapi import Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, Float, Integer, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from common import config, http
from common.auth import ensure_patient_scope, require_role
from common.errors import AppError, not_found
from common.kit import ServiceKit, new_id, row, utcnow
from common.logging import log
from common.telemetry import metrics

kit = ServiceKit("billing-service", "billing")
r = kit.router
CODES = {"consultation": "OPD-CONS", "lab": "LAB", "medicine": "PHARM", "admission": "IPD-ADM", "bed": "IPD-BED"}
GST = {"medicine": 0.05}


class Charge(kit.Base):
    __tablename__ = "charges"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(16), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    code: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(String(160))
    qty: Mapped[float] = mapped_column(Float, default=1)
    unit_price: Mapped[float] = mapped_column(Float)
    amount: Mapped[float] = mapped_column(Float)
    ref: Mapped[str | None] = mapped_column(String(40), nullable=True)
    invoice_id: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class Invoice(kit.Base):
    __tablename__ = "invoices"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    patient_id: Mapped[str] = mapped_column(String(16), index=True)
    type: Mapped[str] = mapped_column(String(8))
    items_json: Mapped[str] = mapped_column(Text)
    subtotal: Mapped[float] = mapped_column(Float)
    tax: Mapped[float] = mapped_column(Float)
    total: Mapped[float] = mapped_column(Float)
    paid: Mapped[float] = mapped_column(Float, default=0)
    status: Mapped[str] = mapped_column(String(12), default="unpaid")
    claim_status: Mapped[str] = mapped_column(String(16), default="none")
    documents_json: Mapped[str] = mapped_column(Text, default="[]")
    admission_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    pdf_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class Payment(kit.Base):
    __tablename__ = "payments"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    invoice_id: Mapped[str] = mapped_column(String(16), index=True)
    amount: Mapped[float] = mapped_column(Float)
    method: Mapped[str] = mapped_column(String(16))
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class ClaimCheck(kit.Base):
    __tablename__ = "claim_checks"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    invoice_id: Mapped[str] = mapped_column(String(16), index=True)
    findings_json: Mapped[str] = mapped_column(Text)
    ready: Mapped[bool] = mapped_column(default=False)
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class InvoiceIn(BaseModel):
    patient_id: str
    type: str = Field(default="opd", pattern="^(opd|ipd)$")


class PaymentIn(BaseModel):
    amount: float = Field(gt=0)
    method: str = Field(default="card", pattern="^(card|upi|cash|insurance)$")


class DocIn(BaseModel):
    kind: str = Field(pattern="^(id_proof|discharge_summary|prescription|lab_reports|pre_authorization|policy_card)$")


class PrecheckIn(BaseModel):
    invoice_id: str


def _charge(s, pid, kind, desc, unit_price, qty=1, ref=None):
    s.add(Charge(id=new_id("CH"), patient_id=pid, kind=kind, code=CODES[kind], description=desc, qty=qty,
                 unit_price=unit_price, amount=round(unit_price * qty, 2), ref=ref))


def compute_totals(items: list[dict]) -> tuple[float, float, float]:
    """Invoice totals (unit tested): subtotal + item-level GST = total."""
    sub = round(sum(i["amount"] for i in items), 2)
    tax = round(sum(i["amount"] * GST.get(i["kind"], 0) for i in items), 2)
    return sub, tax, round(sub + tax, 2)


def _pdf(inv: Invoice) -> bytes:
    """Minimal single-page PDF (no external dependency)."""
    lines = [f"CityCare Multi-Specialty Hospital (fictional) - Invoice {inv.id}", f"Patient: {inv.patient_id}   Type: {inv.type.upper()}",
             f"Date: {inv.created_at:%Y-%m-%d %H:%M}", " "]
    for i in json.loads(inv.items_json):
        lines.append(f"{i['code']:<9} {i['description'][:48]:<48} {i['qty']:>4g} x {i['unit_price']:>8.2f} = {i['amount']:>10.2f}")
    lines += [" ", f"Subtotal: {inv.subtotal:.2f}   Tax: {inv.tax:.2f}   TOTAL: INR {inv.total:.2f}", "Synthetic training data - not a real bill."]
    esc = lambda t: t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    content = "BT /F1 9 Tf 40 800 Td 12 TL " + " ".join(f"({esc(l)}) '" for l in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(content)} >>\nstream\n{content}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>"]
    out, offs = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offs)
    out += f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF"
    return out.encode("latin-1", "replace")


def _store_pdf(inv: Invoice) -> str:
    data = _pdf(inv)
    cs = config.env("AZURE_STORAGE_CONNECTION_STRING")
    if cs:
        try:
            from azure.storage.blob import BlobServiceClient, ContentSettings
            name = config.env("INVOICE_CONTAINER", "invoices")
            cc = BlobServiceClient.from_connection_string(cs).get_container_client(name)
            if not cc.exists():
                cc.create_container()  # private container, only ours; other containers are never touched
            cc.get_blob_client(f"{inv.id}.pdf").upload_blob(data, overwrite=True, content_settings=ContentSettings(content_type="application/pdf"))
            return f"blob://{name}/{inv.id}.pdf"
        except Exception as e:
            log("invoice.blob_failed", "WARNING", error_code="DEP_UNAVAILABLE", exception=type(e).__name__)
    p = config.DATA_DIR / "invoices"
    p.mkdir(exist_ok=True)
    (p / f"{inv.id}.pdf").write_bytes(data)
    return f"local://invoices/{inv.id}.pdf"


def _generate(s, pid, type_, admission_id=None) -> Invoice:
    charges = s.scalars(select(Charge).where(Charge.patient_id == pid, Charge.invoice_id.is_(None))).all()
    if not charges:
        raise AppError("NOTHING_TO_BILL", "No uninvoiced charges for this patient", 409)
    inv = Invoice(id=new_id("INV"), patient_id=pid, type=type_, items_json="[]", subtotal=0, tax=0, total=0, admission_id=admission_id)
    items = []
    for c in charges:
        c.invoice_id = inv.id
        items.append({"code": c.code, "kind": c.kind, "description": c.description, "qty": c.qty,
                      "unit_price": c.unit_price, "amount": c.amount, "ref": c.ref})
    inv.items_json = json.dumps(items)
    inv.subtotal, inv.tax, inv.total = compute_totals(items)
    inv.created_at = utcnow()
    s.add(inv)
    s.flush()
    inv.pdf_url = _store_pdf(inv)
    kit.publish(s, "InvoiceGenerated", {"invoice_id": inv.id, "amount": inv.total, "type": type_}, patient_id=pid)
    metrics.inc("sh.invoices.generated", type=type_)
    return inv


@r.get("/charges")
def charges(patient_id: str, uninvoiced: bool = False, user=Depends(require_role("billing_officer", "admin", "patient"))):
    ensure_patient_scope(user, patient_id)
    with kit.session() as s:
        stmt = select(Charge).where(Charge.patient_id == patient_id)
        if uninvoiced:
            stmt = stmt.where(Charge.invoice_id.is_(None))
        return [row(c) for c in s.scalars(stmt.order_by(Charge.at))]


@r.get("/billing/pending")
def pending(user=Depends(require_role("billing_officer", "admin"))):
    """Patients with uninvoiced charges."""
    with kit.session() as s:
        out: dict = {}
        for c in s.scalars(select(Charge).where(Charge.invoice_id.is_(None))):
            o = out.setdefault(c.patient_id, {"patient_id": c.patient_id, "items": 0, "amount": 0.0})
            o["items"] += 1
            o["amount"] = round(o["amount"] + c.amount, 2)
        return list(out.values())


@r.post("/invoices", status_code=201)
def create_invoice(body: InvoiceIn, user=Depends(require_role("billing_officer", "admin"))):
    with kit.session() as s:
        inv = _generate(s, body.patient_id, body.type)
        kit.audit(s, user, "invoice.create", f"invoice/{inv.id}", body.patient_id)
        return row(inv)


@r.get("/invoices")
def invoices(patient_id: str | None = None, status: str | None = None,
             user=Depends(require_role("billing_officer", "admin", "patient"))):
    if user.role == "patient":
        patient_id = user.patient_id
    with kit.session() as s:
        stmt = select(Invoice)
        if patient_id:
            stmt = stmt.where(Invoice.patient_id == patient_id)
        if status:
            stmt = stmt.where(Invoice.status == status)
        return [row(i) for i in s.scalars(stmt.order_by(Invoice.created_at.desc()).limit(200))]


def _inv(s, iid, user) -> Invoice:
    inv = s.get(Invoice, iid)
    if not inv:
        raise not_found("invoice")
    ensure_patient_scope(user, inv.patient_id, f"invoice/{iid}")
    return inv


@r.get("/invoices/{iid}")
def invoice(iid: str, user=Depends(require_role("billing_officer", "admin", "patient"))):
    with kit.session() as s:
        inv = _inv(s, iid, user)
        d = row(inv)
        d["payments"] = [row(p) for p in s.scalars(select(Payment).where(Payment.invoice_id == iid))]
        d["claim_checks"] = [row(c) for c in s.scalars(select(ClaimCheck).where(ClaimCheck.invoice_id == iid).order_by(ClaimCheck.at.desc()))]
        kit.audit(s, user, "invoice.read", f"invoice/{iid}", inv.patient_id)
        return d


@r.get("/invoices/{iid}/pdf")
def invoice_pdf(iid: str, user=Depends(require_role("billing_officer", "admin", "patient"))):
    with kit.session() as s:
        inv = _inv(s, iid, user)
        return Response(_pdf(inv), media_type="application/pdf",
                        headers={"content-disposition": f'inline; filename="{iid}.pdf"'})


@r.post("/invoices/{iid}/payments", status_code=201)
def pay(iid: str, body: PaymentIn, user=Depends(require_role("billing_officer", "patient"))):
    with kit.session() as s:
        inv = _inv(s, iid, user)
        due = round(inv.total - inv.paid, 2)
        if body.amount > due + 0.01:
            raise AppError("VALIDATION_ERROR", f"Amount exceeds balance due ({due})", 422)
        p = Payment(id=new_id("PAY"), invoice_id=iid, amount=body.amount, method=body.method)
        s.add(p)
        inv.paid = round(inv.paid + body.amount, 2)
        inv.status = "paid" if inv.paid >= inv.total - 0.01 else "partial"
        kit.publish(s, "PaymentReceived", {"invoice_id": iid, "amount": body.amount, "status": inv.status}, patient_id=inv.patient_id)
        kit.audit(s, user, "payment.create", f"invoice/{iid}", inv.patient_id)
        return row(inv)


@r.post("/invoices/{iid}/documents")
def add_doc(iid: str, body: DocIn, user=Depends(require_role("billing_officer"))):
    with kit.session() as s:
        inv = _inv(s, iid, user)
        docs = set(json.loads(inv.documents_json))
        docs.add(body.kind)
        inv.documents_json = json.dumps(sorted(docs))
        return row(inv)


def precheck_rules(inv: dict, patient: dict) -> list[dict]:
    """Deterministic claim pre-check rules (tariff and claim rules in the knowledge base)."""
    f = []
    docs = set(inv.get("documents") or [])
    if not patient.get("insurance_id"):
        f.append({"severity": "blocker", "code": "NO_POLICY", "message": "No insurance policy on file for the patient"})
    need = {"id_proof", "policy_card"} | ({"discharge_summary", "pre_authorization"} if inv["type"] == "ipd" else set())
    kinds = {i["kind"] for i in inv["items"]}
    if "medicine" in kinds:
        need.add("prescription")
    if "lab" in kinds:
        need.add("lab_reports")
    for d in sorted(need - docs):
        f.append({"severity": "blocker", "code": "MISSING_DOC", "message": f"Missing document: {d.replace('_', ' ')}"})
    for i in inv["items"]:
        if not i.get("code"):
            f.append({"severity": "error", "code": "NO_CODE", "message": f"Item without tariff code: {i['description']}"})
        if i["amount"] != round(i["unit_price"] * i["qty"], 2):
            f.append({"severity": "error", "code": "AMOUNT_MISMATCH", "message": f"Amount does not match qty x price: {i['description']}"})
    sub = round(sum(i["amount"] for i in inv["items"]), 2)
    if abs(sub - inv["subtotal"]) > 0.01:
        f.append({"severity": "error", "code": "TOTAL_MISMATCH", "message": "Invoice subtotal does not reconcile with items"})
    if inv["type"] == "opd" and inv["total"] > 50000:
        f.append({"severity": "warning", "code": "HIGH_OPD", "message": "OPD claim above 50,000 usually needs pre-authorization"})
    return f


@r.post("/claims/precheck")
def precheck(body: PrecheckIn, user=Depends(require_role("billing_officer", "admin"))):
    with kit.session() as s:
        inv = _inv(s, body.invoice_id, user)
        d = row(inv)
    patient = http.call("patient", "GET", f"/v1/patients/{d['patient_id']}")
    findings = precheck_rules(d, patient)
    ready = not any(x["severity"] in ("blocker", "error") for x in findings)
    with kit.session() as s:
        c = ClaimCheck(id=new_id("CC"), invoice_id=body.invoice_id, findings_json=json.dumps(findings), ready=ready)
        s.add(c)
        inv = s.get(Invoice, body.invoice_id)
        inv.claim_status = "ready" if ready else "needs_attention"
        kit.audit(s, user, "claim.precheck", f"invoice/{body.invoice_id}", d["patient_id"])
        return {"invoice_id": body.invoice_id, "ready": ready, "findings": findings,
                "insurer": patient.get("insurance_provider"), "checked_at": c.at.isoformat()}


@r.post("/claims/{iid}/submit")
def submit_claim(iid: str, user=Depends(require_role("billing_officer"))):
    """Mock insurer: accepts claims that passed pre-check. Submission is a human-approved (L2) action."""
    with kit.session() as s:
        inv = _inv(s, iid, user)
        if inv.claim_status != "ready":
            raise AppError("CLAIM_NOT_READY", "Run pre-check and resolve findings first", 409)
        inv.claim_status = "submitted"
        kit.audit(s, user, "claim.submit", f"invoice/{iid}", inv.patient_id)
        return {"invoice_id": iid, "claim_status": "submitted", "insurer_ref": new_id("CLM"), "mock": True}


@r.get("/billing/stats")
def stats(user=Depends(require_role("admin", "billing_officer"))):
    with kit.session() as s:
        invs = s.scalars(select(Invoice)).all()
        return {"invoices": len(invs), "billed": round(sum(i.total for i in invs), 2), "collected": round(sum(i.paid for i in invs), 2),
                "unpaid": sum(i.status != "paid" for i in invs),
                "claims_ready": sum(i.claim_status == "ready" for i in invs)}


# ---------- charges from events (saga participant) ----------
@kit.on("EncounterClosed")
def on_encounter(s, env):
    d = env["data"]
    if d.get("kind") == "ipd":
        return
    _charge(s, d["patient_id"], "consultation", f"Consultation ({(d.get('department_id') or 'OPD').replace('-', ' ')})",
            float(d.get("fee") or 500), ref=d["encounter_id"])


@kit.on("LabResultReady")
def on_lab(s, env):
    d = env["data"]
    for t in d.get("tests", []):
        _charge(s, d["patient_id"], "lab", f"Lab test: {t['name']}", float(t["price"]), ref=d["order_id"])


@kit.on("MedicationDispensed")
def on_meds(s, env):
    d = env["data"]
    for i in d["items"]:
        _charge(s, d["patient_id"], "medicine", i["name"], float(i["unit_price"]), qty=i["qty"], ref=d["prescription_id"])


@kit.on("PatientAdmitted")
def on_admit(s, env):
    d = env["data"]
    _charge(s, d["patient_id"], "admission", f"Admission & registration ({d.get('ward_name', 'ward')})", 1500, ref=d["admission_id"])


@kit.on("PatientDischarged")
def on_discharge(s, env):
    d = env["data"]
    _charge(s, d["patient_id"], "bed", f"Bed charges - {d.get('ward_name', 'ward')}", float(d.get("daily_rate", 2000)),
            qty=max(1, int(d.get("days", 1))), ref=d["admission_id"])
    s.flush()
    _generate(s, d["patient_id"], "ipd", d["admission_id"])  # IPD invoice closes the admission saga


@kit.on("AdmissionCancelled")
def on_admission_cancelled(s, env):
    """Saga compensation: reverse uninvoiced admission charges."""
    for c in s.scalars(select(Charge).where(Charge.ref == env["data"]["admission_id"], Charge.invoice_id.is_(None))):
        s.delete(c)


@kit.on("PatientRegistered")
def on_registered(s, env):
    pass  # billing account opened lazily on first charge


app = kit.create_app()
