"""Local event broker (development stand-in for Azure Service Bus topics/subscriptions).
One queue per subscribing service, at-least-once push delivery, exponential backoff, max delivery
count, dead-letter queue with replay. Use Azure Service Bus in the cloud by setting
SERVICEBUS_CONNECTION_STRING; this broker is then idle."""
import threading
import time
import uuid
from collections import deque

import httpx
from fastapi import Depends
from pydantic import BaseModel

from common import config
from common.auth import require_role, service_token
from common.catalog import CRITICAL_EVENTS, SUBSCRIPTIONS, all_subscriptions
from common.errors import AppError
from common.kit import ServiceKit
from common.logging import log
from common.telemetry import metrics

kit = ServiceKit("event-broker", "broker")
r = kit.router
MAX_DELIVERY = int(config.env("MAX_DELIVERY_COUNT", "5"))
SERVICES = sorted(all_subscriptions().keys())

lock = threading.Lock()
queues: dict[str, deque] = {s: deque() for s in SERVICES}
stats = {s: {"delivered": 0, "dead_lettered": 0, "retries": 0, "last_error": None, "consumer_up": True} for s in SERVICES}
dlq: list[dict] = []
published = {"count": 0}


def enqueue(service: str, env: dict, delivery_count: int = 0):
    with lock:
        queues[service].append({"env": env, "dc": delivery_count, "next_at": 0.0, "enq": time.time()})


def _dead_letter(service, msg, reason):
    et = msg["env"].get("event_type", "unknown") if isinstance(msg["env"], dict) else "unknown"
    dlq.append({"id": uuid.uuid4().hex[:10], "subscription": service, "event_type": et, "reason": reason[:200],
                "delivery_count": msg["dc"], "at": time.time(), "envelope": msg["env"]})
    stats[service]["dead_lettered"] += 1
    metrics.inc("sh.events.dead_lettered", event_type=et, service=service)
    log("event.dead_lettered", "ERROR", error_code="EVENT_DEAD_LETTER", event_type=et, subscription=service, reason=reason[:120])


def worker(service: str):
    client = httpx.Client(timeout=10.0)
    url = config.service_url(service) + "/internal/events"
    while True:
        with lock:
            msg = queues[service][0] if queues[service] else None
        if not msg or msg["next_at"] > time.time():
            time.sleep(0.2)
            continue
        try:
            resp = client.post(url, json=msg["env"], headers={"authorization": f"Bearer {service_token()}",
                                                               "x-delivery-count": str(msg["dc"] + 1)})
            stats[service]["consumer_up"] = True
        except httpx.TransportError as e:  # consumer down: message stays queued (backlog grows)
            stats[service]["consumer_up"] = False
            stats[service]["last_error"] = f"unreachable: {type(e).__name__}"
            msg["next_at"] = time.time() + 3
            continue
        msg["dc"] += 1
        if resp.status_code < 300:
            with lock:
                queues[service].popleft()
            stats[service]["delivered"] += 1
        elif resp.status_code == 422 or msg["dc"] >= MAX_DELIVERY:
            with lock:
                queues[service].popleft()
            _dead_letter(service, msg, f"HTTP {resp.status_code}: {resp.text[:150]}")
        else:
            stats[service]["retries"] += 1
            stats[service]["last_error"] = f"HTTP {resp.status_code}"
            msg["next_at"] = time.time() + min(30, 2 ** msg["dc"])


def gauges():
    while True:
        now = time.time()
        for s in SERVICES:
            q = list(queues[s])
            metrics.gauge("sh.broker.active", len(q), subscription=s)
            metrics.gauge("sh.broker.oldest_age_s", round(now - q[0]["enq"], 1) if q else 0, subscription=s)
        metrics.gauge("sh.broker.dlq", len(dlq))
        time.sleep(5)


for _s in SERVICES:
    kit.background.append((lambda s: (lambda: worker(s)))(_s))
kit.background.append(gauges)


@r.post("/publish")
def publish(env: dict, user=Depends(require_role("service"))):
    et = env.get("event_type")
    published["count"] += 1
    for s in SUBSCRIPTIONS.get(et, []):
        enqueue(s, env)
    return {"accepted": True, "subscribers": SUBSCRIPTIONS.get(et, [])}


class InjectIn(BaseModel):
    subscription: str
    payload: dict


@r.post("/inject")
def inject(body: InjectIn, user=Depends(require_role("sre", "admin"))):
    """Incident drill 5: publish a malformed event straight onto a subscription."""
    if body.subscription not in queues:
        raise AppError("VALIDATION_ERROR", "unknown subscription", 422)
    enqueue(body.subscription, body.payload)
    log("drill.malformed_event_injected", "WARNING", subscription=body.subscription)
    return {"injected": True}


@r.get("/stats")
def get_stats(user=Depends(require_role("sre", "admin"))):
    now = time.time()
    subs = []
    for s in SERVICES:
        q = list(queues[s])
        crit = sum(1 for m in q if isinstance(m["env"], dict) and m["env"].get("event_type") in CRITICAL_EVENTS)
        subs.append({"subscription": s, "active": len(q), "critical_active": crit,
                     "oldest_age_s": round(now - q[0]["enq"], 1) if q else 0, **stats[s],
                     "dlq": sum(1 for d in dlq if d["subscription"] == s)})
    return {"transport": "azure-service-bus" if config.SERVICEBUS_CONNECTION_STRING else "local-broker",
            "published": published["count"], "subscriptions": subs, "dead_letter_total": len(dlq),
            "max_delivery_count": MAX_DELIVERY}


@r.get("/dlq")
def get_dlq(user=Depends(require_role("sre", "admin"))):
    return [{k: v for k, v in d.items()} for d in dlq[-100:]]


@r.post("/dlq/{did}/replay")
def replay(did: str, user=Depends(require_role("sre", "admin"))):
    for d in dlq:
        if d["id"] == did:
            dlq.remove(d)
            enqueue(d["subscription"], d["envelope"])
            log("dlq.replayed", "INFO", subscription=d["subscription"], event_type=d["event_type"])
            return {"replayed": True}
    raise AppError("NOT_FOUND", "dead-letter message not found", 404)


@r.delete("/dlq/{did}")
def discard(did: str, user=Depends(require_role("sre", "admin"))):
    for d in dlq:
        if d["id"] == did:
            dlq.remove(d)
            log("dlq.discarded", "WARNING", subscription=d["subscription"], event_type=d["event_type"])
            return {"discarded": True}
    raise AppError("NOT_FOUND", "dead-letter message not found", 404)


app = kit.create_app()
