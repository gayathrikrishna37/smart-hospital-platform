"""Outbound service calls: timeout, retry with backoff, circuit breaker, correlation + trace propagation."""
import time

import httpx

from . import config
from .auth import service_token
from .context import correlation_id_var
from .errors import AppError
from .logging import log
from .telemetry import inject_headers, metrics, span


class _Breaker:
    def __init__(self):
        self.failures = 0
        self.open_until = 0.0


_breakers: dict[str, _Breaker] = {}
_client = httpx.Client(timeout=5.0)


def call(service: str, method: str, path: str, *, token: str | None = None, json=None, params=None,
         timeout: float = 5.0, retries: int = 2):
    b = _breakers.setdefault(service, _Breaker())
    if time.time() < b.open_until:
        metrics.inc("sh.circuit.rejected", target=service)
        raise AppError("DEP_UNAVAILABLE", f"{service} temporarily unavailable (circuit open)", 503)
    url = config.service_url(service) + path
    headers = {"x-correlation-id": correlation_id_var.get() or "", "authorization": f"Bearer {token or service_token()}"}
    idempotent = method.upper() in ("GET", "PUT", "DELETE")
    err = "DEP_UNAVAILABLE"
    for attempt in range(retries + 1):
        try:
            with span("dependency.call", target=service, method=method, path=path.split("?")[0]):
                inject_headers(headers)
                r = _client.request(method, url, json=json, params=params, headers=headers, timeout=timeout)
            if r.status_code >= 500:
                err = "DEP_UNAVAILABLE"
                if idempotent and attempt < retries:
                    time.sleep(0.2 * 2 ** attempt)
                    continue
                break
            b.failures = 0
            if r.status_code >= 400:
                try:
                    e = r.json().get("error", {})
                except Exception:
                    e = {}
                raise AppError(e.get("code", "DEP_ERROR"), e.get("message", f"{service} returned {r.status_code}"),
                               r.status_code)
            return r.json() if r.content else None
        except httpx.TimeoutException:
            err = "DEP_TIMEOUT"
        except httpx.TransportError:
            err = "DEP_UNAVAILABLE"
        if attempt < retries:
            time.sleep(0.2 * 2 ** attempt)
    b.failures += 1
    metrics.inc("sh.dependency.failures", target=service, code=err)
    if b.failures >= 5:
        b.open_until = time.time() + 30
        metrics.inc("sh.circuit.opened", target=service)
        log("circuit.opened", "ERROR", error_code=err, target=service)
    raise AppError(err, f"{service} is unavailable", 503)
