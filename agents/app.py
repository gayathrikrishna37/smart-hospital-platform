"""Agent service: orchestrator API, human approval queue, conversation memory, consented preferences,
A2A agent cards/tasks, agent run log, and event-driven agents (critical labs, prescriptions)."""
import datetime as dt
import json
import time
import uuid

from fastapi import Depends
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, Float, Integer, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from common import config, http
from common.auth import User, create_token, current_user, require_role
from common.errors import AppError, not_found
from common.kit import ServiceKit, new_id, row, utcnow
from common.logging import log, patient_ref
from common.telemetry import metrics, span

kit = ServiceKit("agent-service", "agents")
r = kit.router

from . import llm, orchestrator, rag  # noqa: E402  (after kit so logging/telemetry are configured)
from .guardrails import EMERGENCY_ADVICE, GuardrailBlocked, red_flags, screen_input  # noqa: E402
from .tools import ToolContext  # noqa: E402

APPROVAL_TIMEOUT_MIN = int(config.env("APPROVAL_TIMEOUT_MIN", "120"))


class Approval(kit.Base):
    __tablename__ = "approvals"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    agent: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(32))
    role: Mapped[str] = mapped_column(String(24), index=True)
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    payload_json: Mapped[str] = mapped_column(Text)
    draft_text: Mapped[str] = mapped_column(Text)
    final_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    sources_json: Mapped[str] = mapped_column(Text, default="[]")
    patient_ref: Mapped[str | None] = mapped_column(String(16), nullable=True)
    requested_by: Mapped[str] = mapped_column(String(64))
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class AgentRun(kit.Base):
    __tablename__ = "agent_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(20))
    duration_ms: Mapped[float] = mapped_column(Float)
    tools_json: Mapped[str] = mapped_column(Text, default="[]")
    guardrail: Mapped[str | None] = mapped_column(String(40), nullable=True)
    user_role: Mapped[str] = mapped_column(String(24))
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Session(kit.Base):
    __tablename__ = "sessions"  # short-term memory (conversation and workflow state)
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    owner: Mapped[str] = mapped_column(String(64))
    agent: Mapped[str] = mapped_column(String(32))
    state_json: Mapped[str] = mapped_column(Text, default="{}")
    history_json: Mapped[str] = mapped_column(Text, default="[]")
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class Preference(kit.Base):
    __tablename__ = "preferences"  # long-term memory: non-clinical, consented only
    owner: Mapped[str] = mapped_column(String(64), primary_key=True)
    language: Mapped[str] = mapped_column(String(20), default="English")
    reminder_channel: Mapped[str] = mapped_column(String(10), default="sms")
    consent: Mapped[bool] = mapped_column(default=False)


# ---------------- core runner ----------------
def _run(agent: str, task: dict, user: User, session_id: str | None = None) -> dict:
    sid = session_id or uuid.uuid4().hex
    t0 = time.perf_counter()
    with kit.session() as s:
        sess = s.get(Session, sid)
        if sess and sess.owner != user.sub:
            raise AppError("AUTH_FORBIDDEN", "Not your session", 403)
        state = json.loads(sess.state_json) if sess else {}
        history = json.loads(sess.history_json) if sess else []
    task["state"] = state
    out = orchestrator.run(agent, task, user, sid)
    res = out.get("result") or {}
    reply = out.get("reply") or res.get("reply") or ""
    approval_id = None
    with kit.session() as s:
        if out.get("status") == "pending_approval" and res.get("approval"):
            ap = res["approval"]
            approval_id = new_id("AP")
            s.add(Approval(id=approval_id, agent=agent, action=ap["action"], role=ap["role"], title=ap["title"],
                           payload_json=json.dumps(ap["payload"]), draft_text=ap["draft_text"],
                           sources_json=json.dumps(res.get("sources", [])), patient_ref=patient_ref(ap.get("patient_id")),
                           requested_by=user.sub))
            metrics.inc("sh.agent.approvals", agent=agent, outcome="requested")
        if task.get("kind", "chat") == "chat":
            history = (history + [{"role": "user", "text": task.get("message", "")[:500]}, {"role": "assistant", "text": reply[:1500]}])[-20:]
            sess = s.get(Session, sid) or Session(id=sid, owner=user.sub, agent=agent)
            sess.state_json, sess.history_json, sess.updated_at = json.dumps(res.get("state", state)), json.dumps(history), utcnow()
            s.merge(sess)
        s.add(AgentRun(agent=agent, status=out.get("status") or "ok", duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                       tools_json=json.dumps(res.get("tool_calls", [])), guardrail=out.get("blocked") or (",".join(out.get("red_flag") or []) or None),
                       user_role=user.role))
    return {"session_id": sid, "agent": agent, "reply": reply, "status": out.get("status") or "ok", "data": res.get("data", {}),
            "sources": res.get("sources", []), "approval_id": approval_id, "ai_generated": True,
            "tool_calls": res.get("tool_calls", []), "red_flags": out.get("red_flag") or []}


# ---------------- chat + direct agent endpoints ----------------
class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None
    agent: str | None = None


@r.post("/chat")
def chat(body: ChatIn, user: User = Depends(current_user)):
    agent = body.agent or orchestrator.ROLE_DEFAULT.get(user.role, "concierge")
    return _run(agent, {"kind": "chat", "message": body.message}, user, body.session_id)


class AskIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


@r.post("/public/ask")
def public_ask(body: AskIn):
    """Anonymous website assistant: FAQ only, no tools beyond the knowledge base."""
    guest = User(sub="guest", role="guest")
    t0 = time.perf_counter()
    if red_flags(body.message):
        metrics.inc("sh.agent.guardrail_blocks", agent="concierge", rule="red_flag_escalation")
        return {"reply": EMERGENCY_ADVICE, "status": "escalated", "sources": [], "ai_generated": True}
    try:
        screen_input("concierge", body.message)
    except GuardrailBlocked as e:
        metrics.inc("sh.agent.runs", agent="concierge", status="blocked")
        return {"reply": e.message, "status": "blocked", "sources": [], "ai_generated": True}
    with span("agent.run", agent="concierge", intent="public_faq"):
        res = orchestrator.AGENTS["concierge"].answer_faq(ToolContext("concierge", guest), body.message)
    metrics.inc("sh.agent.runs", agent="concierge", status="ok")
    metrics.observe("sh.agent.duration_ms", (time.perf_counter() - t0) * 1000, agent="concierge")
    if any(w in body.message.lower() for w in ("book", "appointment")):
        res["reply"] += "\n\nTo book, sign in to the patient portal and I can do it for you in a few messages."
    return {"reply": res["reply"], "status": "ok", "sources": res["sources"], "ai_generated": True}


class TriageIn(BaseModel):
    symptoms: str = Field(min_length=2, max_length=2000)
    vitals: dict | None = None
    age: int | None = Field(default=None, ge=0, le=120)
    encounter_id: str | None = None


@r.post("/triage")
def triage(body: TriageIn, user=Depends(require_role("nurse", "doctor"))):
    return _run("triage", {"kind": "triage", **body.model_dump()}, user)


class DocIn(BaseModel):
    encounter_id: str
    kind: str = Field(default="encounter", pattern="^(encounter|discharge)$")


@r.post("/documentation/draft")
def doc_draft(body: DocIn, user=Depends(require_role("doctor"))):
    return _run("clinical_docs", {"kind": "draft", "encounter_id": body.encounter_id, "summary_kind": body.kind}, user)


class LabExplainIn(BaseModel):
    order_id: str


@r.post("/lab/explain")
def lab_explain(body: LabExplainIn, user=Depends(require_role("doctor"))):
    return _run("lab_results", {"kind": "explain", "order_id": body.order_id}, user)


class RxCheckIn(BaseModel):
    prescription_id: str


@r.post("/pharmacy/check")
def rx_check(body: RxCheckIn, user=Depends(require_role("pharmacist", "doctor"))):
    return _run("pharmacy_safety", {"kind": "check", "prescription_id": body.prescription_id}, user)


class InvoiceIn(BaseModel):
    invoice_id: str


@r.post("/billing/precheck")
def bill_precheck(body: InvoiceIn, user=Depends(require_role("billing_officer"))):
    return _run("billing_insurance", {"kind": "precheck", "invoice_id": body.invoice_id}, user)


@r.post("/billing/explain")
def bill_explain(body: InvoiceIn, user=Depends(require_role("billing_officer", "patient"))):
    return _run("billing_insurance", {"kind": "explain", "invoice_id": body.invoice_id}, user)


@r.get("/ops/brief")
def ops_brief(user=Depends(require_role("admin"))):
    return _run("operations", {"kind": "brief"}, user)


# ---------------- human approval queue ----------------
@r.get("/approvals")
def approvals(status: str = "pending", user: User = Depends(current_user)):
    with kit.session() as s:
        stmt = select(Approval).where(Approval.status.in_(status.split(",")))
        if user.role not in ("admin",):
            stmt = stmt.where(Approval.role == user.role)
        return [row(a) for a in s.scalars(stmt.order_by(Approval.created_at.desc()).limit(100))]


class DecideIn(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    edited_text: str | None = Field(default=None, max_length=8000)
    reason: str | None = Field(default=None, max_length=300)


@r.post("/approvals/{aid}/decide")
def decide(aid: str, body: DecideIn, user: User = Depends(current_user)):
    with kit.session() as s:
        a = s.get(Approval, aid)
        if not a:
            raise not_found("approval")
        if a.role != user.role:
            from common.auth import deny
            deny(user, f"approval/{aid}", "wrong approver role")
        if a.status != "pending":
            raise AppError("INVALID_STATE", f"Approval already {a.status}", 409)
        payload = json.loads(a.payload_json)
        text = (body.edited_text or a.draft_text).strip()
    wait_ms = (utcnow() - a.created_at).total_seconds() * 1000
    result = None
    with span("approval.wait", agent=a.agent, role=a.role, outcome=body.decision, wait_ms=round(wait_ms)):
        if body.decision == "approve":  # execution through the owning service API, with the approver's identity
            tok = user.token
            if a.action == "save_summary":
                result = http.call("emr", "POST", "/v1/summaries", token=tok, json={**payload, "text": text, "approved_by": user.sub})
            elif a.action == "release_result":
                result = http.call("lab", "POST", f"/v1/lab/results/{payload['result_id']}/release", token=tok, json={"explanation": text})
            elif a.action == "submit_claim":
                result = http.call("billing", "POST", f"/v1/claims/{payload['invoice_id']}/submit", token=tok)
    metrics.inc("sh.agent.approvals", agent=a.agent, outcome="approved" if body.decision == "approve" else "rejected")
    metrics.observe("sh.agent.approval_wait_ms", wait_ms, agent=a.agent)
    with kit.session() as s:
        a = s.get(Approval, aid)
        a.status = "approved" if body.decision == "approve" else "rejected"
        a.decided_by, a.decided_at, a.reason, a.final_text = user.sub, utcnow(), body.reason, text
        a.result_json = json.dumps(result) if result else None
        kit.audit(s, user, f"approval.{a.status}", f"approval/{aid}", None, purpose=a.action)
        return row(a)


def expire_approvals():
    while True:
        try:
            with kit.session() as s:
                cutoff = utcnow() - dt.timedelta(minutes=APPROVAL_TIMEOUT_MIN)
                for a in s.scalars(select(Approval).where(Approval.status == "pending", Approval.created_at < cutoff)):
                    a.status = "expired"
                    metrics.inc("sh.agent.approvals", agent=a.agent, outcome="expired")
                    kit.failed_work(s, "approval", a.id, "APPROVAL_EXPIRED", a.title)
                    log("approval.expired", "WARNING", error_code="APPROVAL_EXPIRED", agent=a.agent)
        except Exception as e:
            log("approval.expiry_error", "ERROR", exception=type(e).__name__)
        time.sleep(30)


kit.background.append(expire_approvals)


# ---------------- memory: sessions and consented preferences ----------------
@r.get("/sessions/{sid}")
def get_session(sid: str, user: User = Depends(current_user)):
    with kit.session() as s:
        x = s.get(Session, sid)
        if not x or x.owner != user.sub:
            raise not_found("session")
        return {"id": x.id, "agent": x.agent, "history": json.loads(x.history_json)}


class PrefIn(BaseModel):
    language: str = "English"
    reminder_channel: str = Field(default="sms", pattern="^(sms|email)$")
    consent: bool


@r.get("/preferences")
def get_pref(user: User = Depends(current_user)):
    with kit.session() as s:
        p = s.get(Preference, user.sub)
        return row(p) if p else {"owner": user.sub, "consent": False}


@r.put("/preferences")
def put_pref(body: PrefIn, user: User = Depends(current_user)):
    with kit.session() as s:
        if not body.consent:  # without consent nothing is remembered
            p = s.get(Preference, user.sub)
            if p:
                s.delete(p)
            return {"owner": user.sub, "consent": False}
        p = Preference(owner=user.sub, **body.model_dump())
        s.merge(p)
        return body.model_dump()


# ---------------- observability for the agents dashboard ----------------
@r.get("/runs")
def runs(limit: int = 100, user=Depends(require_role("admin", "sre"))):
    with kit.session() as s:
        return [row(x) for x in s.scalars(select(AgentRun).order_by(AgentRun.id.desc()).limit(min(limit, 500)))]


@r.get("/agents")
def agents():
    return [{"id": k, **v, "a2a": f"/a2a/{k}/card"} for k, v in orchestrator.AGENT_CARDS.items()]


@r.get("/status")
def status(user: User = Depends(current_user)):
    return {"llm": "azure-openai" if llm.enabled() else "rule-based fallback (set AOAI_ENDPOINT/AOAI_API_KEY)",
            "deployment": llm.CHAT if llm.enabled() else None, "rag_index": "azure-ai-search" if rag.SEARCH_ENDPOINT else "local-bm25",
            "kb_chunks": len(rag.CHUNKS), "langgraph": orchestrator.HAS_LANGGRAPH}


@r.get("/kb/search")
def kb(q: str, user=Depends(require_role("admin", "doctor", "nurse", "pharmacist", "billing_officer"))):
    return rag.retrieve(q, k=5)


# ---------------- event-driven agents ----------------
def _svc_user(role: str) -> User:
    return User(sub="svc:agents", role="service", name="agent-service", token=create_token("svc:agents", "service", "agents", ttl=600))


@kit.on("CriticalLabValueDetected")
def on_critical(s, env):
    """L3: the Lab Results Agent alerts the ordering doctor at once."""
    t0 = time.perf_counter()
    res = orchestrator.run_task("lab_results", {"kind": "critical", "data": env["data"]}, _svc_user("service"))
    s.add(AgentRun(agent="lab_results", status="ok", duration_ms=round((time.perf_counter() - t0) * 1000, 1),
                   tools_json=json.dumps(res.get("tool_calls", [])), user_role="event"))
    metrics.inc("sh.agent.runs", agent="lab_results", status="ok")


@kit.on("PrescriptionIssued")
def on_rx(s, env):
    """L1: Pharmacy Safety Agent pre-screens every new prescription for the pharmacist."""
    d = env["data"]
    t0 = time.perf_counter()
    try:
        res = orchestrator.AGENTS["pharmacy_safety"].check(ToolContext("pharmacy_safety", _svc_user("service")), d["prescription_id"],
                                                          rx={"patient_id": d["patient_id"], "items": d["items"]}, save=False)
        for attempt in range(5):  # the pharmacy queue row is created by its own consumer of the same event
            try:
                http.call("pharmacy", "PUT", f"/v1/pharmacy/queue/{d['prescription_id']}/warnings",
                          json={"safety_status": res["data"]["safety_status"], "warnings": res["data"]["warnings"]}, retries=0)
                break
            except AppError as e:
                if e.status != 404 or attempt == 4:
                    raise
                time.sleep(1)
        status = "ok"
    except AppError:
        status = "failed"
        raise
    finally:
        s.add(AgentRun(agent="pharmacy_safety", status=status if 'status' in locals() else "failed",
                       duration_ms=round((time.perf_counter() - t0) * 1000, 1), user_role="event"))
        metrics.inc("sh.agent.runs", agent="pharmacy_safety", status=status if 'status' in locals() else "failed")


@kit.on("LabResultReady")
def on_result(s, env):
    if env["data"].get("abnormal"):
        metrics.inc("sh.agent.runs", agent="lab_results", status="ok")
        s.add(AgentRun(agent="lab_results", status="flagged_abnormal", duration_ms=0, user_role="event"))


app = kit.create_app()


# ---------------- A2A: agent cards and tasks ----------------
@app.get("/a2a/{agent}/card", tags=["a2a"])
def card(agent: str):
    c = orchestrator.AGENT_CARDS.get(agent)
    if not c:
        raise not_found("agent")
    return {"name": c["name"], "id": agent, "version": "1.0", "url": f"/a2a/{agent}/tasks", "capabilities": {"streaming": False},
            "skills": [{"id": x.replace(" ", "_"), "name": x} for x in c["skills"]], "autonomy": c["autonomy"],
            "authentication": {"schemes": ["bearer"]}}


class A2ATask(BaseModel):
    task: dict


@app.post("/a2a/{agent}/tasks", tags=["a2a"])
def a2a_task(agent: str, body: A2ATask, user: User = Depends(current_user)):
    if agent not in orchestrator.AGENT_CARDS:
        raise not_found("agent")
    return {"id": uuid.uuid4().hex, "status": "completed", "result": orchestrator.run_task(agent, body.task, user)}


# ---------------- MCP: each agent's tool allow-list served over JSON-RPC (MCP streamable-HTTP, tools only) ----------------
import inspect  # noqa: E402

from .guardrails import TOOL_ALLOWLIST  # noqa: E402
from .tools import TOOLS  # noqa: E402

_PY2JSON = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}


def _schema(fn) -> dict:
    props, req = {}, []
    for name, p in list(inspect.signature(fn).parameters.items())[1:]:
        ann = p.annotation
        base = getattr(ann, "__origin__", None) or (ann.__args__[0] if hasattr(ann, "__args__") else ann)
        props[name] = {"type": _PY2JSON.get(base if isinstance(base, type) else ann, "string")}
        if p.default is inspect.Parameter.empty:
            req.append(name)
    return {"type": "object", "properties": props, "required": req}


@app.post("/mcp/{agent}", tags=["mcp"])
def mcp(agent: str, msg: dict, user: User = Depends(current_user)):
    """Minimal MCP server: initialize, tools/list, tools/call. Same allow-list, RBAC (user token) and tracing as the agents."""
    card_ = orchestrator.AGENT_CARDS.get(agent)
    if not card_:
        raise not_found("agent")
    if user.role not in card_["roles"] and user.role not in ("admin", "service"):
        raise AppError("AUTH_FORBIDDEN", "Not permitted", 403)
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    ok = lambda result: {"jsonrpc": "2.0", "id": mid, "result": result}  # noqa: E731
    if method == "initialize":
        return ok({"protocolVersion": "2025-03-26", "capabilities": {"tools": {}},
                   "serverInfo": {"name": f"citycare-{agent}-tools", "version": "1.0"}})
    if method == "tools/list":
        return ok({"tools": [{"name": t, "description": (TOOLS[t].__doc__ or t.replace("_", " ")).strip(), "inputSchema": _schema(TOOLS[t])}
                             for t in sorted(TOOL_ALLOWLIST.get(agent, set())) if t in TOOLS]})
    if method == "tools/call":
        try:
            out = ToolContext(agent=agent, user=user).call(params.get("name", ""), **(params.get("arguments") or {}))
            return ok({"content": [{"type": "text", "text": json.dumps(out, default=str)[:20000]}], "isError": False})
        except (GuardrailBlocked, AppError, TypeError) as e:
            return ok({"content": [{"type": "text", "text": getattr(e, "message", str(e))}], "isError": True})
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Unknown method {method}"}}
