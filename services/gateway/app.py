"""API gateway (Container App with external ingress; Azure API Management is the drop-in alternative).
Routing, JWT validation, rate limiting, request-size limits, correlation ids, platform aggregation
endpoints for the dashboards, and hosting of the web front end."""
import asyncio
import time
import uuid
from collections import defaultdict, deque

import httpx
import jwt
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from common import config
from common.auth import decode_token, service_token
from common.context import correlation_id_var
from common.logging import RECENT, log, setup_logging
from common.telemetry import inject_headers, metrics, setup_telemetry, span

setup_logging("api-gateway")
setup_telemetry("api-gateway")

SERVICES = ["identity", "patient", "doctor_staff", "appointment", "emr", "lab", "pharmacy", "billing",
            "bed_ward", "notification", "agents", "broker"]
PUBLIC = [("POST", "identity", "v1/auth/login"), ("POST", "identity", "v1/auth/signup"), ("GET", "identity", "v1/roles"),
          ("GET", "doctor_staff", ""), ("POST", "agents", "v1/public/ask"), ("GET", "lab", "v1/lab/catalog")]
MAX_BODY = 1_000_000
RATE = int(config.env("RATE_LIMIT_PER_MIN", "600"))
LOGIN_RATE = int(config.env("LOGIN_RATE_LIMIT_PER_MIN", "30"))
_hits: dict[str, deque] = defaultdict(deque)

app = FastAPI(title="Smart Hospital API Gateway", version="1.0")
client = httpx.AsyncClient(timeout=30.0)
FRONTEND = config.ROOT / "frontend"


def _rate_ok(key: str, limit: int) -> bool:
    now = time.time()
    q = _hits[key]
    while q and q[0] < now - 60:
        q.popleft()
    if len(q) >= limit:
        return False
    q.append(now)
    return True


def _err(code, msg, status, cid):
    return JSONResponse({"error": {"code": code, "message": msg, "correlation_id": cid}}, status_code=status,
                        headers={"x-correlation-id": cid})


def _is_public(method, svc, path):
    return any(m == method and s == svc and path.startswith(p) for m, s, p in PUBLIC)


@app.get("/health")
def health():
    return {"status": "ok", "service": "api-gateway"}


@app.get("/ready")
async def ready():
    return {"status": "ready"}


async def _role(request: Request):
    h = request.headers.get("authorization", "")
    if not h.lower().startswith("bearer "):
        return None
    try:
        return decode_token(h[7:]).get("role")
    except jwt.InvalidTokenError:
        return None


# ---------------- platform aggregation (SRE / admin dashboards) ----------------
async def _fanout(path: str, services=None, timeout=4.0):
    headers = {"authorization": f"Bearer {service_token()}"}

    async def one(s):
        t0 = time.perf_counter()
        try:
            r = await client.get(config.service_url(s) + path, headers=headers, timeout=timeout)
            return s, r.status_code, (r.json() if r.content else None), round((time.perf_counter() - t0) * 1000, 1)
        except Exception as e:
            return s, 0, {"error": type(e).__name__}, round((time.perf_counter() - t0) * 1000, 1)
    return await asyncio.gather(*(one(s) for s in (services or SERVICES)))


@app.api_route("/api/platform/{what}", methods=["GET"])
async def platform(what: str, request: Request):
    cid = request.headers.get("x-correlation-id") or f"c-{uuid.uuid4().hex[:10]}"
    role = await _role(request)
    allowed = {"health": ("admin", "sre"), "metrics": ("admin", "sre"), "logs": ("sre", "admin"), "audit": ("admin",)}
    if what not in allowed:
        return _err("NOT_FOUND", "unknown platform endpoint", 404, cid)
    if role not in allowed[what]:
        metrics.inc("sh.auth.failures", reason="forbidden", service="gateway")
        log("access.denied", "WARNING", error_code="AUTH_FORBIDDEN", user_role=role, operation=f"GET /api/platform/{what}", audit=True)
        return _err("AUTH_FORBIDDEN", "Not permitted", 403 if role else 401, cid)
    if what == "health":
        res = await _fanout("/ready")
        out = [{"service": s, "status": "up" if code == 200 else "down", "http": code, "latency_ms": ms,
                "transport": (body or {}).get("transport") if isinstance(body, dict) else None} for s, code, body, ms in res]
        out.insert(0, {"service": "gateway", "status": "up", "http": 200, "latency_ms": 0})
        return out
    if what == "metrics":
        res = await _fanout("/metrics-lite")
        data = {s: body for s, code, body, _ in res if code == 200}
        data["gateway"] = metrics.snapshot()
        return data
    if what == "logs":
        res = await _fanout("/logs-lite")
        rows = [x for s, code, body, _ in res if code == 200 for x in body] + list(RECENT)[-200:]
        rows.sort(key=lambda x: x.get("ts", ""), reverse=True)
        return rows[:600]
    if what == "audit":
        res = await _fanout("/v1/audit?limit=150", [s for s in SERVICES if s not in ("broker",)])
        rows = [x for s, code, body, _ in res if code == 200 for x in body]
        rows.sort(key=lambda x: x.get("ts", ""), reverse=True)
        return rows[:800]


# ---------------- reverse proxy ----------------
@app.api_route("/api/{svc}/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy(svc: str, path: str, request: Request):
    cid = request.headers.get("x-correlation-id") or f"c-{uuid.uuid4().hex[:10]}"
    correlation_id_var.set(cid)
    t0 = time.perf_counter()
    ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "?").split(",")[0]
    role = "anonymous"
    status = 500
    with span("gateway.request", route=f"{request.method} /{svc}", correlation_id=cid) as sp:
        try:
            if svc not in SERVICES:
                status = 404
                return _err("NOT_FOUND", "Unknown API", 404, cid)
            if path.startswith(("internal", "metrics-lite", "logs-lite")) or path in ("v1/publish", "v1/inject"):
                status = 404
                return _err("NOT_FOUND", "Not exposed", 404, cid)
            limit_key = f"login:{ip}" if path.endswith("auth/login") else f"ip:{ip}"
            if not _rate_ok(limit_key, LOGIN_RATE if limit_key.startswith("login") else RATE):
                status = 429
                metrics.inc("sh.gateway.throttled", service=svc)
                return _err("RATE_LIMITED", "Too many requests, slow down", 429, cid)
            body = await request.body()
            if len(body) > MAX_BODY:
                status = 413
                return _err("PAYLOAD_TOO_LARGE", "Request body too large", 413, cid)
            if not _is_public(request.method, svc, path):
                h = request.headers.get("authorization", "")
                try:
                    claims = decode_token(h[7:]) if h.lower().startswith("bearer ") else None
                except jwt.ExpiredSignatureError:
                    claims, reason = None, "expired"
                except jwt.InvalidTokenError:
                    claims, reason = None, "invalid_signature"
                else:
                    reason = "missing"
                if not claims:
                    status = 401
                    metrics.inc("sh.auth.failures", reason=reason, service="gateway")
                    log("auth.invalid", "WARNING", error_code="AUTH_INVALID", reason=reason, source=ip,
                        operation=f"{request.method} /api/{svc}")
                    return _err("AUTH_INVALID", "Authentication required", 401, cid)
                role = claims.get("role", "?")
            headers = {k: v for k, v in request.headers.items() if k.lower() in ("authorization", "content-type", "accept")}
            headers["x-correlation-id"] = cid
            headers["x-forwarded-for"] = ip
            inject_headers(headers)
            url = f"{config.service_url(svc)}/{path}"
            try:
                r = await client.request(request.method, url, params=request.query_params, content=body, headers=headers)
            except httpx.TimeoutException:
                status = 504
                return _err("DEP_TIMEOUT", f"{svc} timed out", 504, cid)
            except httpx.TransportError:
                status = 503
                return _err("DEP_UNAVAILABLE", f"{svc} is unavailable", 503, cid)
            status = r.status_code
            out_headers = {"x-correlation-id": cid}
            for h in ("content-type", "content-disposition"):
                if h in r.headers:
                    out_headers[h] = r.headers[h]
            return Response(r.content, status_code=r.status_code, headers=out_headers)
        finally:
            dur = (time.perf_counter() - t0) * 1000
            if sp is not None:
                sp.set_attribute("status", status)
                sp.set_attribute("role", role)
            op = f"{request.method} /api/{svc}"
            metrics.inc("http.requests", service="gateway", route=op, status=str(status))
            metrics.observe("http.duration_ms", dur, service="gateway", route=op)
            if svc == "appointment" and request.method == "POST" and path.rstrip("/") == "v1/appointments":
                metrics.observe("sh.booking.latency_ms", dur)
            log("gateway.request", "WARNING" if status >= 500 else "INFO", operation=op, status=status,
                duration_ms=round(dur, 1), user_role=role)


# ---------------- front end ----------------
if FRONTEND.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND), name="assets")


@app.get("/")
@app.get("/{page}")
def index(page: str = ""):
    return FileResponse(FRONTEND / "index.html")
