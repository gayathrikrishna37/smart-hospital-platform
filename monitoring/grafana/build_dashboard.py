"""Generates monitoring/grafana/dashboards/smart-hospital.json (Grafana dashboard, Prometheus data source).

Mirrors the six monitoring areas of the KQL workbook (monitoring/queries/*.kql) in PromQL:
platform health, clinical operations, events & messaging, AI agents & LLM, security, SLOs.
Run:  python monitoring/grafana/build_dashboard.py
"""
import json
import pathlib

DS = {"type": "prometheus", "uid": "prometheus"}
OUT = pathlib.Path(__file__).parent / "dashboards" / "smart-hospital.json"
panels, _id, _y = [], [0], [0]


def nid():
    _id[0] += 1
    return _id[0]


def row(title):
    panels.append({"type": "row", "title": title, "id": nid(), "collapsed": False,
                   "gridPos": {"h": 1, "w": 24, "x": 0, "y": _y[0]}, "panels": []})
    _y[0] += 1


def place(items, h=8):
    """items: list of (width, panel) laid out left to right on one line."""
    x = 0
    for w, p in items:
        p["gridPos"] = {"h": h, "w": w, "x": x, "y": _y[0]}
        p["id"] = nid()
        p["datasource"] = DS
        panels.append(p)
        x += w
    _y[0] += h


def tgt(expr, legend="", instant=False):
    return {"datasource": DS, "expr": expr, "legendFormat": legend, "refId": chr(65 + len(legend) % 26),
            **({"instant": True, "range": False} if instant else {"range": True})}


def ts(title, targets, unit="short", desc="", stack=False, thresholds=None):
    fc = {"unit": unit, "custom": {"lineWidth": 2, "fillOpacity": 12 if stack else 6, "showPoints": "never",
                                   "stacking": {"mode": "normal" if stack else "none"}}}
    if thresholds:
        fc["thresholds"] = {"mode": "absolute", "steps": thresholds}
        fc["custom"]["thresholdsStyle"] = {"mode": "dashed"}
    return {"type": "timeseries", "title": title, "description": desc, "targets": fix(targets),
            "fieldConfig": {"defaults": fc, "overrides": []},
            "options": {"legend": {"displayMode": "list", "placement": "bottom"}, "tooltip": {"mode": "multi"}}}


def stat(title, expr, unit="short", steps=None, desc="", decimals=None):
    d = {"unit": unit, "thresholds": {"mode": "absolute", "steps": steps or [{"color": "green", "value": None}]}}
    if decimals is not None:
        d["decimals"] = decimals
    return {"type": "stat", "title": title, "description": desc, "targets": fix([tgt(expr, instant=True)]),
            "fieldConfig": {"defaults": d, "overrides": []},
            "options": {"colorMode": "background", "graphMode": "none", "reduceOptions": {"calcs": ["lastNotNull"]}}}


def bars(title, expr, legend, unit="short", steps=None, maxv=None, desc=""):
    d = {"unit": unit, "min": 0, "thresholds": {"mode": "absolute", "steps": steps or [{"color": "blue", "value": None}]}}
    if maxv is not None:
        d["max"] = maxv
    return {"type": "bargauge", "title": title, "description": desc, "targets": fix([tgt(expr, legend, instant=True)]),
            "fieldConfig": {"defaults": d, "overrides": []},
            "options": {"orientation": "horizontal", "displayMode": "basic", "showUnfilled": True,
                        "reduceOptions": {"calcs": ["lastNotNull"]}}}


def fix(targets):
    for i, t in enumerate(targets):
        t["refId"] = chr(65 + i)
    return targets


GOOD, WARN, BAD = "green", "orange", "red"
p95 = lambda m, by="": f"histogram_quantile(0.95, sum by (le{',' + by if by else ''}) (rate({m}_bucket[5m])))"

# ---------------------------------------------------------------- headline
row("Overview")
place([
    (4, stat("Requests / s", 'sum(rate(http_requests_total[5m]))', "reqps", decimals=2)),
    (4, stat("5xx error rate", '(sum(rate(http_requests_total{status=~"5.."}[5m])) or vector(0)) / clamp_min(sum(rate(http_requests_total[5m])), 1e-9)',
             "percentunit", [{"color": GOOD, "value": None}, {"color": WARN, "value": 0.01}, {"color": BAD, "value": 0.05}], decimals=2)),
    (4, stat("p95 latency, clinical services (SLO < 800 ms)", '(histogram_quantile(0.95, sum by (le) (rate(http_duration_ms_bucket{service!~"agents|gateway"}[5m]))) >= 0) or vector(0)', "ms",
             [{"color": GOOD, "value": None}, {"color": WARN, "value": 500}, {"color": BAD, "value": 800}], decimals=0)),
    (4, stat("Services reporting", 'count(count by (job) (target_info{job=~".+-service"}))', "short",
             [{"color": BAD, "value": None}, {"color": GOOD, "value": 13}], "13 expected")),
    (4, stat("Highest ward occupancy", 'max(sh_beds_occupancy_ratio)', "percentunit",
             [{"color": GOOD, "value": None}, {"color": WARN, "value": 0.75}, {"color": BAD, "value": 0.85}], decimals=0)),
    (4, stat("Dead-letter queue", 'sum(sh_broker_dlq) or vector(0)', "short",
             [{"color": GOOD, "value": None}, {"color": BAD, "value": 1}])),
], h=5)

# ---------------------------------------------------------------- platform
row("Platform health (gateway + 12 services)")
place([
    (8, ts("Request rate by service", [tgt('sum by (service) (rate(http_requests_total[5m]))', "{{service}}")], "reqps")),
    (8, ts("Error rate by service (4xx / 5xx)", [
        tgt('sum by (service) (rate(http_requests_total{status=~"5.."}[5m]))', "{{service}} 5xx"),
        tgt('sum by (service) (rate(http_requests_total{status=~"4.."}[5m]))', "{{service}} 4xx")], "reqps")),
    (8, ts("p95 latency by service", [tgt(p95("http_duration_ms", "service"), "{{service}}")], "ms",
           thresholds=[{"color": GOOD, "value": None}, {"color": BAD, "value": 800}])),
])
place([
    (12, ts("Slowest routes (p95)", [tgt(f'topk(8, {p95("http_duration_ms", "route")})', "{{route}}")], "ms")),
    (12, ts("Application errors by code", [tgt('sum by (code) (increase(sh_errors_total[5m]))', "{{code}}")], "short", stack=True)),
])

# ---------------------------------------------------------------- clinical
row("Clinical operations")
place([
    (8, ts("Appointments booked (per 5 min) by department", [tgt('sum by (department) (increase(sh_appointments_booked_total[5m]))', "{{department}}")], stack=True)),
    (8, ts("Booking channel mix", [tgt('sum by (channel) (increase(sh_appointments_booked_total[1h]))', "{{channel}}")], stack=True)),
    (8, bars("Bed occupancy by ward", 'sh_beds_occupancy_ratio', "{{ward}}", "percentunit",
             [{"color": GOOD, "value": None}, {"color": WARN, "value": 0.75}, {"color": BAD, "value": 0.85}], 1, "85% = surge line")),
])
place([
    (6, ts("Booking latency p95", [tgt(p95("sh_booking_latency_ms"), "p95")], "ms")),
    (6, ts("Slot conflicts (double-booking blocked)", [tgt('sum by (department) (increase(sh_appointments_conflicts_total[5m]))', "{{department}}")])),
    (6, ts("Lab turnaround p95 by test group", [tgt(p95("sh_lab_turnaround_ms", "test_group"), "{{test_group}}")], "ms")),
    (6, ts("Critical lab alerts & ack time p95", [tgt('sum by (status) (increase(sh_lab_critical_alerts_total[15m]))', "alerts {{status}}"),
                                                    tgt(p95("sh_lab_critical_ack_ms") + " / 1000", "ack p95 (s)")])),
])
place([
    (8, ts("Prescriptions issued", [tgt('sum(increase(sh_prescriptions_issued_total[15m]))', "prescriptions")])),
    (8, ts("Invoices generated by type", [tgt('sum by (type) (increase(sh_invoices_generated_total[15m]))', "{{type}}")], stack=True)),
    (8, ts("Notifications sent / retried", [tgt('sum by (channel) (increase(sh_notifications_sent_total[15m]))', "sent {{channel}}"),
                                              tgt('sum by (channel) (increase(sh_notifications_retried_total[15m]))', "retried {{channel}}")])),
])

# ---------------------------------------------------------------- messaging
row("Events & messaging (outbox -> broker -> consumers)")
place([
    (8, ts("Events published by type", [tgt('sum by (event_type) (rate(sh_events_published_total[5m]))', "{{event_type}}")], "ops")),
    (8, ts("Events consumed by service", [tgt('sum by (service) (rate(sh_events_consumed_total[5m]))', "{{service}}")], "ops")),
    (8, ts("End-to-end event latency p95", [tgt(p95("sh_events_latency_ms", "event_type"), "{{event_type}}")], "ms")),
])
place([
    (8, ts("Outbox backlog by service", [tgt('sum by (service) (sh_outbox_backlog)', "{{service}}")])),
    (8, ts("Broker: in-flight & oldest message age", [tgt('sum by (subscription) (sh_broker_active)', "active {{subscription}}"),
                                                       tgt('max by (subscription) (sh_broker_oldest_age_s)', "oldest age s {{subscription}}")])),
    (8, ts("Dead-letter queue", [tgt('sum(sh_broker_dlq) or vector(0)', "DLQ")], thresholds=[{"color": GOOD, "value": None}, {"color": BAD, "value": 1}])),
])

# ---------------------------------------------------------------- AI
row("AI agents & LLM (decision support)")
place([
    (8, ts("Agent runs by agent / status", [tgt('sum by (agent, status) (increase(sh_agent_runs_total[5m]))', "{{agent}} {{status}}")], stack=True)),
    (8, ts("LLM tokens by agent", [tgt('sum by (agent) (increase(sh_llm_tokens_total[5m]))', "{{agent}}")], stack=True)),
    (8, ts("LLM latency p95 / calls", [tgt(p95("sh_llm_latency_ms", "deployment"), "p95 ms {{deployment}}")], "ms")),
])
place([
    (6, ts("Guardrail blocks by rule", [tgt('sum by (rule) (increase(sh_agent_guardrail_blocks_total[15m]))', "{{rule}}")], stack=True)),
    (6, ts("Human approvals by outcome", [tgt('sum by (outcome) (increase(sh_agent_approvals_total[15m]))', "{{outcome}}")], stack=True)),
    (6, ts("RAG queries (hit / empty) & latency p95", [tgt('sum by (result) (increase(sh_rag_queries_total[15m]))', "{{result}}"),
                                                        tgt(p95("sh_rag_latency_ms"), "p95 ms")])),
    (6, ts("Agent tool calls by tool", [tgt('sum by (tool) (increase(sh_agent_tool_calls_total[15m]))', "{{tool}}")], stack=True)),
])

# ---------------------------------------------------------------- security
row("Security & audit")
place([
    (8, ts("Logins by role / auth failures", [tgt('sum by (role) (increase(sh_auth_logins_total[15m]))', "login {{role}}"),
                                               tgt('sum by (reason) (increase(sh_auth_failures_total[15m]))', "failure {{reason}}")])),
    (8, ts("Forbidden (RBAC denials) by role", [tgt('sum by (role) (increase(sh_auth_forbidden_total[15m]))', "{{role}}")], stack=True)),
    (8, ts("Audit events by action", [tgt('sum by (action) (increase(sh_audit_events_total[15m]))', "{{action}}")], stack=True)),
])

dash = {
    "uid": "smart-hospital", "title": "Smart Hospital - Operations", "tags": ["smart-hospital"],
    "timezone": "browser", "schemaVersion": 39, "version": 1, "refresh": "30s",
    "time": {"from": "now-1h", "to": "now"}, "panels": panels, "editable": True,
    "annotations": {"list": []}, "templating": {"list": []},
}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(dash, indent=1))
print(f"wrote {OUT} ({len(panels)} panels)")
