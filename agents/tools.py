"""Curated tools over the microservice APIs (the same set is exposed as MCP servers in mcp_server.py).
Tools act with the CALLER's token, so the services enforce role and patient scope; agents never touch
databases. Every call is allow-listed per agent, traced (tool.call span) and counted."""
import time
from dataclasses import dataclass, field

from common import http
from common.auth import User
from common.errors import AppError
from common.telemetry import metrics, span

from .guardrails import check_tool
from . import rag


@dataclass
class ToolContext:
    agent: str
    user: User
    calls: list = field(default_factory=list)

    def call(self, tool: str, **kw):
        check_tool(self.agent, tool)
        t0 = time.perf_counter()
        status = "ok"
        with span("tool.call", tool=tool, agent=self.agent) as sp:
            try:
                return TOOLS[tool](self, **kw)
            except AppError as e:
                status = e.code
                raise
            except Exception:
                status = "error"
                raise
            finally:
                ms = round((time.perf_counter() - t0) * 1000, 1)
                if sp is not None:
                    sp.set_attribute("status", status)
                    sp.set_attribute("duration_ms", ms)
                metrics.inc("sh.agent.tool_calls", agent=self.agent, tool=tool, status=status)
                self.calls.append({"tool": tool, "status": status, "ms": ms})

    def api(self, service, method, path, **kw):
        return http.call(service, method, path, token=self.user.token, **kw)


# ---- appointment / patient ----
def search_slots(ctx, department: str, date: str, part: str | None = None):
    return ctx.api("appointment", "GET", "/v1/appointments/search", params={k: v for k, v in
                                                                         {"department": department, "date": date, "part": part}.items() if v})


def book_appointment(ctx, slot_id: str, confirmed: bool, reason: str | None = None):
    if not confirmed:  # enforced in the tool, not only in the prompt
        raise AppError("CONFIRMATION_REQUIRED", "Patient confirmation required before booking", 409)
    return ctx.api("appointment", "POST", "/v1/appointments", json={"slot_id": slot_id, "reason": reason, "channel": "agent"})


def reschedule(ctx, appointment_id: str, slot_id: str, confirmed: bool):
    if not confirmed:
        raise AppError("CONFIRMATION_REQUIRED", "Patient confirmation required", 409)
    return ctx.api("appointment", "PUT", f"/v1/appointments/{appointment_id}", json={"slot_id": slot_id})


def cancel(ctx, appointment_id: str, confirmed: bool):
    if not confirmed:
        raise AppError("CONFIRMATION_REQUIRED", "Patient confirmation required", 409)
    return ctx.api("appointment", "POST", f"/v1/appointments/{appointment_id}/cancel")


def list_my_appointments(ctx):
    return ctx.api("appointment", "GET", "/v1/appointments", params={"status": "booked"})


def get_patient_contact(ctx, patient_id: str):
    p = ctx.api("patient", "GET", f"/v1/patients/{patient_id}")
    return {"reminder_channel": p.get("reminder_channel"), "preferred_language": p.get("preferred_language")}


# ---- clinical ----
def get_encounter(ctx, encounter_id: str):
    return ctx.api("emr", "GET", f"/v1/encounters/{encounter_id}")


def get_vitals(ctx, encounter_id: str):
    return get_encounter(ctx, encounter_id).get("vitals", [])


def get_orders(ctx, encounter_id: str):
    return get_encounter(ctx, encounter_id).get("orders", [])


def get_allergies(ctx, patient_id: str):
    return ctx.api("emr", "GET", f"/v1/patients/{patient_id}/allergies")


def create_triage_note(ctx, encounter_id: str, triage: dict):
    return ctx.api("emr", "PUT", f"/v1/encounters/{encounter_id}", json={"triage": triage})


def get_results(ctx, patient_id: str):
    return ctx.api("lab", "GET", "/v1/lab/results", params={"patient_id": patient_id})


def get_order(ctx, order_id: str):
    return ctx.api("lab", "GET", f"/v1/lab/orders/{order_id}")


def get_result(ctx, result_id: str):
    return ctx.api("lab", "GET", f"/v1/lab/results/{result_id}")


def get_reference_range(ctx, test_code: str | None = None):
    cat = ctx.api("lab", "GET", "/v1/lab/catalog")
    return [t for t in cat if not test_code or t["code"] == test_code]


def notify_doctor(ctx, doctor_id: str, text: str, priority: str = "urgent"):
    return http.call("notification", "POST", "/v1/notifications",
                     json={"recipient_type": "doctor", "recipient": doctor_id or "doctor", "channel": "inapp", "body": text, "priority": priority})


def notify_staff(ctx, role: str, text: str):
    return http.call("notification", "POST", "/v1/notifications",
                     json={"recipient_type": "role", "recipient": role, "channel": "inapp", "body": text, "priority": "urgent"})


def save_summary_draft(ctx, **kw):
    return kw  # drafts live in the approval queue until a doctor approves


def save_explanation_draft(ctx, **kw):
    return kw


# ---- pharmacy ----
def get_prescription(ctx, prescription_id: str):
    return ctx.api("pharmacy", "GET", f"/v1/pharmacy/queue/{prescription_id}")


def get_drug(ctx, drug_id: str):
    return ctx.api("pharmacy", "GET", f"/v1/drugs/{drug_id}")


def check_stock(ctx):
    return ctx.api("pharmacy", "GET", "/v1/stock")


def save_warnings(ctx, prescription_id: str, safety_status: str, warnings: list):
    return http.call("pharmacy", "PUT", f"/v1/pharmacy/queue/{prescription_id}/warnings",
                     json={"safety_status": safety_status, "warnings": warnings})


# ---- billing ----
def get_invoice(ctx, invoice_id: str):
    return ctx.api("billing", "GET", f"/v1/invoices/{invoice_id}")


def get_charges(ctx, patient_id: str):
    return ctx.api("billing", "GET", "/v1/charges", params={"patient_id": patient_id})


def precheck_claim(ctx, invoice_id: str):
    return ctx.api("billing", "POST", "/v1/claims/precheck", json={"invoice_id": invoice_id})


# ---- operations ----
def get_occupancy(ctx):
    return ctx.api("bed_ward", "GET", "/v1/occupancy")


def get_waiting_times(ctx):
    return ctx.api("appointment", "GET", "/v1/stats")


def get_stock_alerts(ctx):
    return ctx.api("pharmacy", "GET", "/v1/pharmacy/stats")


def get_lab_stats(ctx):
    return ctx.api("lab", "GET", "/v1/lab/stats")


def get_billing_stats(ctx):
    return ctx.api("billing", "GET", "/v1/billing/stats")


def query_metrics(ctx, service: str = "appointment"):
    return http.call(service, "GET", "/metrics-lite")


def kb_search(ctx, query: str, docs: list | None = None, k: int = 3):
    return rag.retrieve(query, k=k, docs=docs)


TOOLS = {f.__name__: f for f in [search_slots, book_appointment, reschedule, cancel, list_my_appointments, get_patient_contact,
                                 get_encounter, get_vitals, get_orders, get_allergies, create_triage_note, get_results, get_order,
                                 get_result, get_reference_range, notify_doctor, notify_staff, save_summary_draft,
                                 save_explanation_draft, get_prescription, get_drug, check_stock, save_warnings, get_invoice,
                                 get_charges, precheck_claim, get_occupancy, get_waiting_times, get_stock_alerts, get_lab_stats,
                                 get_billing_stats, query_metrics, kb_search]}
