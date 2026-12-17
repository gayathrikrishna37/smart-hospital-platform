"""Correlation-id middleware + RED metrics + request logging (+ FAULT_DELAY_MS fault injection for drills)."""
import asyncio
import os
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware

from .context import correlation_id_var, user_role_var
from .logging import log
from .telemetry import metrics

QUIET = {"/health", "/ready", "/metrics-lite", "/logs-lite"}


class RequestContextMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, service: str):
        super().__init__(app)
        self.service = service

    async def dispatch(self, request, call_next):
        cid = request.headers.get("x-correlation-id") or f"c-{uuid.uuid4().hex[:10]}"
        tok = correlation_id_var.set(cid)
        rtok = user_role_var.set(None)
        start = time.perf_counter()
        status = 500
        try:
            delay = int(os.environ.get("FAULT_DELAY_MS", "0") or 0)  # drill: slow dependency
            if delay and request.url.path.startswith("/v1"):
                await asyncio.sleep(delay / 1000)
            resp = await call_next(request)
            status = resp.status_code
            resp.headers["x-correlation-id"] = cid
            return resp
        finally:
            dur = (time.perf_counter() - start) * 1000
            route = request.scope.get("route")
            path = getattr(route, "path", request.url.path)
            if path not in QUIET and not path.startswith("/internal"):
                op = f"{request.method} {path}"
                metrics.inc("http.requests", service=self.service, route=op, status=str(status))
                metrics.observe("http.duration_ms", dur, service=self.service, route=op)
                log("http.request", "WARNING" if status >= 500 else "INFO", operation=op,
                    duration_ms=round(dur, 1), status=status)
            correlation_id_var.reset(tok)
            user_role_var.reset(rtok)
