"""Orchestrator Agent (LangGraph). Nodes: input_guard -> route -> agent -> output_guard -> approval|finalize -> audit.
Routes only; never changes clinical data itself. Specialists are reached through an A2A-style task call
(in-process by default, or remote over HTTP when A2A_<AGENT>_URL is set)."""
import re
import time
from typing import Any, TypedDict

import httpx

from common import config
from common.auth import User
from common.errors import AppError
from common.logging import log
from common.telemetry import metrics, span

from .guardrails import EMERGENCY_ADVICE, GuardrailBlocked, red_flags, screen_input, screen_output
from .specialists import BillingInsurance, ClinicalDocs, Concierge, LabResults, Operations, PharmacySafety, Triage
from .tools import ToolContext

try:
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, START, StateGraph
    HAS_LANGGRAPH = True
except Exception:  # pragma: no cover
    HAS_LANGGRAPH = False

AGENTS = {"concierge": Concierge(), "triage": Triage(), "clinical_docs": ClinicalDocs(), "lab_results": LabResults(),
          "pharmacy_safety": PharmacySafety(), "billing_insurance": BillingInsurance(), "operations": Operations()}

AGENT_CARDS = {
    "concierge": {"name": "Appointment Concierge Agent", "autonomy": "L3 (booking after explicit confirmation)",
                  "skills": ["book", "reschedule", "cancel", "hospital FAQ"], "roles": ["patient"]},
    "triage": {"name": "Triage Assistant Agent", "autonomy": "L1 (red flags escalate at once)", "skills": ["urgency", "department"], "roles": ["nurse", "doctor"]},
    "clinical_docs": {"name": "Clinical Documentation Agent", "autonomy": "L2 (doctor approves)", "skills": ["encounter summary", "discharge summary"], "roles": ["doctor"]},
    "lab_results": {"name": "Lab Results Agent", "autonomy": "Critical alert L3; explanation L2", "skills": ["critical alert", "explain results"], "roles": ["doctor"]},
    "pharmacy_safety": {"name": "Pharmacy Safety Agent", "autonomy": "L1 (pharmacist decides)", "skills": ["interactions", "allergies", "dose", "stock"], "roles": ["pharmacist", "doctor"]},
    "billing_insurance": {"name": "Billing and Insurance Agent", "autonomy": "L2 (officer approves submission)", "skills": ["claim pre-check", "bill explanation"], "roles": ["billing_officer", "patient"]},
    "operations": {"name": "Operations Agent", "autonomy": "L1 (advisory)", "skills": ["daily brief", "surge warning"], "roles": ["admin"]},
}
ROLE_DEFAULT = {"patient": "concierge", "nurse": "triage", "doctor": "clinical_docs", "lab_technician": "lab_results",
                "pharmacist": "pharmacy_safety", "billing_officer": "billing_insurance", "admin": "operations",
                "receptionist": "concierge", "sre": "operations"}


def a2a_send(agent: str, task: dict, user: User) -> dict:
    """A2A task call. Remote when A2A_<AGENT>_URL is configured, else the local agent runtime."""
    url = config.env(f"A2A_{agent.upper()}_URL")
    with span("a2a.task", agent=agent, remote=bool(url)):
        if url:
            r = httpx.post(f"{url}/a2a/{agent}/tasks", json={"task": task}, headers={"authorization": f"Bearer {user.token}"}, timeout=30)
            r.raise_for_status()
            return r.json()["result"]
        return run_task(agent, task, user)


def run_task(agent: str, task: dict, user: User) -> dict:
    ctx = ToolContext(agent=agent, user=user)
    a = AGENTS[agent]
    kind = task.get("kind", "chat")
    if agent == "concierge":
        out = a.handle(ctx, task["message"], task.setdefault("state", {})) if kind == "chat" else a.answer_faq(ctx, task["message"])
    elif agent == "triage":
        out = a.run(ctx, task.get("symptoms") or task.get("message", ""), task.get("vitals"), task.get("age"), task.get("encounter_id"))
    elif agent == "clinical_docs":
        eid = task.get("encounter_id") or _find(r"\bE-[A-Z0-9]+\b", task.get("message", ""))
        if not eid:
            return {"agent": agent, "reply": "Please tell me the encounter id (for example E-1A2B3C) to draft a summary.", "status": "need_input",
                    "data": {}, "sources": [], "needs_approval": False, "approval": None, "ai_generated": True}
        out = a.draft(ctx, eid, task.get("summary_kind", "discharge" if "discharge" in task.get("message", "").lower() else "encounter"))
    elif agent == "lab_results":
        if kind == "critical":
            out = a.critical_alert(ctx, task["data"])
        else:
            oid = task.get("order_id") or _find(r"\bLO-[A-Z0-9]+\b", task.get("message", ""))
            if not oid:
                return {"agent": agent, "reply": "Which lab order should I explain? (for example LO-1A2B3C)", "status": "need_input",
                        "data": {}, "sources": [], "needs_approval": False, "approval": None, "ai_generated": True}
            out = a.explain(ctx, oid)
    elif agent == "pharmacy_safety":
        pid = task.get("prescription_id") or _find(r"\bRX-[A-Z0-9]+\b", task.get("message", ""))
        if not pid:
            return {"agent": agent, "reply": "Which prescription should I check? (for example RX-1A2B3C)", "status": "need_input",
                    "data": {}, "sources": [], "needs_approval": False, "approval": None, "ai_generated": True}
        out = a.check(ctx, pid, task.get("rx"))
    elif agent == "billing_insurance":
        iid = task.get("invoice_id") or _find(r"\bINV-[A-Z0-9]+\b", task.get("message", ""))
        if not iid:
            return {"agent": agent, "reply": "Which invoice? (for example INV-1A2B3C)", "status": "need_input",
                    "data": {}, "sources": [], "needs_approval": False, "approval": None, "ai_generated": True}
        out = a.precheck(ctx, iid) if task.get("kind") == "precheck" or "pre-check" in task.get("message", "").lower() \
            or "precheck" in task.get("message", "").lower() or "claim" in task.get("message", "").lower() else a.explain(ctx, iid)
    else:
        out = a.brief(ctx)
    out["tool_calls"] = ctx.calls
    if "state" in task:
        out["state"] = task["state"]
    return out


def _find(pat, text):
    m = re.search(pat, text or "", re.I)
    return m.group(0).upper() if m else None


class ChatState(TypedDict, total=False):
    message: str
    user: Any
    agent: str
    task: dict
    red_flag: list
    blocked: str
    result: dict
    reply: str
    needs_approval: bool
    status: str
    started: float


def input_guard(s: ChatState) -> ChatState:
    u: User = s["user"]
    msg = s["task"].get("message") or s["task"].get("symptoms") or ""
    flags = red_flags(msg, s["task"].get("vitals")) if s["agent"] in ("concierge", "triage") else []
    if flags and s["agent"] == "concierge":  # emergency text in chat is never handled as booking
        metrics.inc("sh.agent.guardrail_blocks", agent=s["agent"], rule="red_flag_escalation")
        return {"red_flag": flags}
    try:
        if msg and s["agent"] != "triage":
            screen_input(s["agent"], msg, u.patient_id, u.role)
    except GuardrailBlocked as e:
        return {"blocked": e.rule, "reply": e.message, "status": "blocked"}
    return {"red_flag": []}


def route(s: ChatState) -> ChatState:
    u: User = s["user"]
    allowed = [a for a, c in AGENT_CARDS.items() if u.role in c["roles"] or u.role == "admin"]
    agent = s["agent"]
    if agent not in AGENT_CARDS or agent not in allowed:
        from .guardrails import block
        block(agent, "agent_not_allowed_for_role")
        return {"blocked": "role", "reply": "That assistant is not available for your role.", "status": "blocked"}
    return {}


def call_agent(s: ChatState) -> ChatState:
    with span("agent.run", agent=s["agent"], intent=s["task"].get("kind", "chat")) as sp:
        try:
            r = a2a_send(s["agent"], s["task"], s["user"])
        except GuardrailBlocked as e:
            return {"blocked": e.rule, "reply": e.message, "status": "blocked"}
        except AppError as e:
            if e.status in (401, 403):
                return {"blocked": "service_denied", "reply": "You don't have access to that information.", "status": "blocked"}
            if e.status == 404:
                return {"result": {"reply": "I couldn't find that record. Please check the id.", "status": "not_found"}, "status": "ok"}
            log("agent.dependency_error", "ERROR", error_code=e.code, agent=s["agent"])
            return {"reply": "Sorry - a hospital system I need is temporarily unavailable. Please try again shortly or contact reception.",
                    "status": "failed"}
        if sp is not None:
            sp.set_attribute("status", r.get("status", "ok"))
        return {"result": r, "status": r.get("status", "ok")}


def output_guard(s: ChatState) -> ChatState:
    r = s.get("result") or {}
    reply = screen_output(s["agent"], r.get("reply", "")) if r.get("reply") else s.get("reply", "")
    return {"reply": reply, "needs_approval": bool(r.get("needs_approval"))}


def approval(s: ChatState) -> ChatState:
    return {"status": "pending_approval"}  # the API layer persists the approval task (see app.py)


def escalate(s: ChatState) -> ChatState:
    try:
        ToolContext("triage", s["user"]).call("notify_staff", role="nurse",
                                              text=f"EMERGENCY red flag in patient chat ({', '.join(s['red_flag'])}) - call the patient now")
    except Exception:
        pass
    return {"reply": EMERGENCY_ADVICE, "status": "escalated",
            "result": {"data": {"red_flags": s["red_flag"], "escalated": True}, "sources": [], "agent": s["agent"]}}


def audit(s: ChatState) -> ChatState:
    status = s.get("status") or "ok"
    metrics.inc("sh.agent.runs", agent=s["agent"], status="blocked" if status == "blocked" else ("failed" if status == "failed" else "ok"))
    metrics.observe("sh.agent.duration_ms", (time.perf_counter() - s["started"]) * 1000, agent=s["agent"])
    log("agent.run", agent=s["agent"], status=status, user_role=s["user"].role)
    return {}


def build_graph():
    g = StateGraph(ChatState)
    for n, fn in [("input_guard", input_guard), ("route", route), ("agent", call_agent), ("output_guard", output_guard),
                  ("approval", approval), ("escalate", escalate), ("audit", audit)]:
        g.add_node(n, fn)
    g.add_edge(START, "input_guard")
    g.add_conditional_edges("input_guard", lambda s: "escalate" if s.get("red_flag") else ("audit" if s.get("blocked") else "route"),
                            {"route": "route", "escalate": "escalate", "audit": "audit"})
    g.add_conditional_edges("route", lambda s: "audit" if s.get("blocked") else "agent", {"agent": "agent", "audit": "audit"})
    g.add_conditional_edges("agent", lambda s: "audit" if s.get("status") in ("blocked", "failed") else "output_guard",
                            {"output_guard": "output_guard", "audit": "audit"})
    g.add_conditional_edges("output_guard", lambda s: "approval" if s.get("needs_approval") else "audit",
                            {"approval": "approval", "audit": "audit"})
    g.add_edge("approval", "audit")
    g.add_edge("escalate", "audit")
    g.add_edge("audit", END)
    return g.compile(checkpointer=MemorySaver())


GRAPH = build_graph() if HAS_LANGGRAPH else None


def run(agent: str, task: dict, user: User, thread_id: str) -> ChatState:
    state: ChatState = {"agent": agent, "task": task, "user": user, "started": time.perf_counter()}
    if GRAPH is not None:
        return GRAPH.invoke(state, config={"configurable": {"thread_id": thread_id}})
    # fallback sequential runner with identical semantics
    for fn in (input_guard,):
        state.update(fn(state))
    if state.get("red_flag"):
        state.update(escalate(state))
    elif not state.get("blocked"):
        state.update(route(state))
        if not state.get("blocked"):
            state.update(call_agent(state))
            if state.get("status") not in ("blocked", "failed"):
                state.update(output_guard(state))
                if state.get("needs_approval"):
                    state.update(approval(state))
    state.update(audit(state))
    return state
