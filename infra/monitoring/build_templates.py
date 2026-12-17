"""Phase 15 - generates the monitoring templates in infra/monitoring/:

  workbooks/0N-<name>.json   six ARM templates (Microsoft.Insights/workbooks), one per dashboard of section 7.6,
                             each with a TimeRange and a (multi-select) Service parameter
  querypack.json             ARM template (Microsoft.OperationalInsights/queryPacks): the six reference queries of
                             section 7.10 + our own queries

Workbook queries run against Application Insights (tables requests, dependencies, traces, customMetrics, ...).
Query-pack queries run in the Log Analytics workspace behind it (tables AppRequests, AppTraces, AppMetrics, ...).
Telemetry carries no names, contacts, clinical text or lab values: patients appear only as hashed patient_ref.

Run:     python infra/monitoring/build_templates.py
Deploy:  bash infra/monitoring/deploy_monitoring.sh   (needs an Application Insights resource)
"""
import json
import uuid
from pathlib import Path

HERE = Path(__file__).parent
AI = "microsoft.insights/components"
T = "timestamp {TimeRange}"                                                     # time-range filter
S = "('*' in ({Service}) or cloud_RoleName in ({Service}))"                     # service filter
M = lambda names: "customMetrics | where " + T + " and " + S + " and name in (" + ", ".join(f'"{n}"' for n in names) + ")"
dim = lambda k: f"tostring(customDimensions.{k})"
TC = "timechart"


def q(title, query, viz="table", width="50"):
    return ("q", title, query.strip(), viz, width)


def note(text):
    return ("md", text)


DASHBOARDS = [
    ("01-platform-service-health", "1. Platform and Service Health", "SRE, on-call", [
        q("Request rate, failure rate and p95 latency per service", f"""
requests | where {T} and {S}
| summarize requests = count(), failed = countif(success == false), p95_ms = percentile(duration, 95) by cloud_RoleName
| extend failure_rate_pct = round(100.0 * failed / requests, 2)
| order by failure_rate_pct desc, p95_ms desc"""),
        q("Request rate per service", f"requests | where {T} and {S} | summarize requests = count() by cloud_RoleName, bin(timestamp, {{TimeRange:grain}})", TC),
        q("SLO: availability (non-5xx) and error budget - target 99.5%", f"""
requests | where {T} and {S}
| summarize total = count(), bad = countif(toint(resultCode) >= 500)
| extend availability_pct = round(100.0 * (total - bad) / total, 3), error_budget_used_pct = round(100.0 * bad / (total * 0.005), 1)""", "tiles"),
        q("SLO: p95 latency per service vs 800 ms", f"requests | where {T} and {S} | summarize p95_ms = percentile(duration, 95) by cloud_RoleName, bin(timestamp, {{TimeRange:grain}}) | extend slo_ms = 800", TC),
        q("Replicas and restarts per service (distinct instances seen)", f"""
union requests, traces | where {T} and {S}
| summarize instances = dcount(cloud_RoleInstance), first_seen = min(timestamp), last_seen = max(timestamp) by cloud_RoleName
| extend restarts = instances - 1"""),
        q("CPU and memory per service (performance counters)", f"""
performanceCounters | where {T} and {S}
| summarize value = avg(value) by name, cloud_RoleName, bin(timestamp, {{TimeRange:grain}})""", TC),
        q("Availability tests", f"""
availabilityResults | where {T}
| summarize runs = count(), passed = countif(success == true), avg_ms = avg(duration) by name, location
| extend availability_pct = round(100.0 * passed / runs, 2)"""),
        q("Deployment revision per service", f"""
requests | where {T} and {S}
| summarize last_seen = max(timestamp), requests = count() by cloud_RoleName, version = application_Version, instance = cloud_RoleInstance
| order by cloud_RoleName asc, last_seen desc"""),
        note("**Application map:** Application Insights > *Application map* shows the gateway calling the 12 services and their "
             "dependencies, built from the same `requests` and `dependencies` telemetry."),
    ]),
    ("02-api-dependency-performance", "2. API and Dependency Performance", "Engineers", [
        q("Top slow operations (p50 / p95 / p99)", f"""
requests | where {T} and {S}
| summarize calls = count(), p50 = percentile(duration, 50), p95 = percentile(duration, 95), p99 = percentile(duration, 99) by cloud_RoleName, name
| top 15 by p95 desc"""),
        q("Error codes by operation", f"""
traces | where {T} and {S} and isnotempty({dim('error_code')})
| summarize errors = count() by error_code = {dim('error_code')}, operation = {dim('operation')}, cloud_RoleName
| order by errors desc"""),
        q("Error codes over time", f"traces | where {T} and {S} and isnotempty({dim('error_code')}) | summarize count() by error_code = {dim('error_code')}, bin(timestamp, {{TimeRange:grain}})", TC),
        q("Outbound dependency calls: failures and p95 by target", f"""
dependencies | where {T} and {S}
| summarize calls = count(), failed = countif(success == false), p95_ms = percentile(duration, 95) by cloud_RoleName, target, type
| extend failure_rate_pct = round(100.0 * failed / calls, 2) | order by failed desc"""),
        q("Database query duration (SQL dependencies, if instrumented)", f"""
dependencies | where {T} and {S} and type in~ ("SQL", "postgresql", "sqlite")
| summarize calls = count(), p95_ms = percentile(duration, 95) by cloud_RoleName, bin(timestamp, {{TimeRange:grain}})""", TC),
        q("Dependency failures and circuit-breaker events", M(["sh.dependency.failures", "sh.circuit.opened", "sh.circuit.rejected"]) +
          f" | summarize value = sum(valueSum) by name, bin(timestamp, {{TimeRange:grain}})", TC),
        q("Gateway throttling (rate limit)", M(["sh.gateway.throttled"]) + f" | summarize throttled = sum(valueSum) by bin(timestamp, {{TimeRange:grain}})", TC),
        note("**Redis hit rate:** not applicable - the platform uses no Redis cache (slot locking uses a database unique "
             "constraint). **DB connections:** read from the PostgreSQL server metrics (Azure Database for PostgreSQL "
             "> Metrics > Active connections) or `pg_stat_activity` on the VM."),
    ]),
    ("03-clinical-operations", "3. Clinical Operations", "Administrator, managers", [
        q("Appointments booked by channel", M(["sh.appointments.booked"]) + f" | summarize booked = sum(valueSum) by channel = {dim('channel')}, bin(timestamp, {{TimeRange:grain}})", TC),
        q("Bookings, no-shows and no-show rate by department", M(["sh.appointments.booked", "sh.appointments.noshow", "sh.appointments.cancelled"]) + f"""
| summarize value = sum(valueSum) by name, department = {dim('department')}
| evaluate pivot(name, sum(value))"""),
        q("OPD wait time by department (check-in to consultation, minutes)", M(["sh.opd.wait_ms"]) + f"""
| summarize avg_wait_min = round(sum(valueSum) / sum(valueCount) / 60000, 1), max_wait_min = round(max(valueMax) / 60000, 1) by department = {dim('department')}"""),
        q("Lab turnaround by test group (minutes)", M(["sh.lab.turnaround_ms"]) + f"""
| summarize avg_tat_min = round(sum(valueSum) / sum(valueCount) / 60000, 1), results = sum(valueCount) by test_group = {dim('test_group')}"""),
        q("Critical lab alerts and acknowledgement time (target < 5 min)", M(["sh.lab.critical_alerts", "sh.lab.critical_ack_ms"]) + """
| summarize alerts = sumif(valueSum, name == "sh.lab.critical_alerts"), avg_ack_s = round(sumif(valueSum, name == "sh.lab.critical_ack_ms") / sumif(valueCount, name == "sh.lab.critical_ack_ms") / 1000, 0)""", "tiles"),
        q("Bed occupancy by ward (surge line 85%)", M(["sh.beds.occupancy_ratio"]) + f" | summarize occupancy_pct = round(100 * avg(value), 0) by ward = {dim('ward')}, bin(timestamp, {{TimeRange:grain}})", TC),
        q("Pharmacy stock alerts", M(["sh.pharmacy.stock_low"]) + f" | summarize alerts = sum(valueSum) by medicine = {dim('medicine')}"),
    ]),
    ("04-messaging-workflow", "4. Messaging and Workflow", "Engineers, SRE", [
        q("Active and dead-letter messages per subscription", M(["sh.broker.active", "sh.broker.dlq"]) +
          f" | summarize value = max(valueMax) by name, subscription = {dim('subscription')}, bin(timestamp, {{TimeRange:grain}})", TC),
        q("Oldest message age per subscription (s)", M(["sh.broker.oldest_age_s"]) + f" | summarize oldest_age_s = max(valueMax) by subscription = {dim('subscription')}, bin(timestamp, {{TimeRange:grain}})", TC),
        q("Publish versus consume rate by event type", M(["sh.events.published", "sh.events.consumed"]) +
          f" | summarize value = sum(valueSum) by name, event_type = {dim('event_type')} | evaluate pivot(name, sum(value))"),
        q("Event end-to-end latency p50 / p95-ish (avg, max) by event type", M(["sh.events.latency_ms"]) +
          f" | summarize avg_ms = round(sum(valueSum) / sum(valueCount), 0), max_ms = max(valueMax) by event_type = {dim('event_type')}"),
        q("Outbox backlog by service", M(["sh.outbox.backlog"]) + f" | summarize backlog = max(valueMax) by service = {dim('service')}, bin(timestamp, {{TimeRange:grain}})", TC),
        q("SLO: messaging - publish failures, duplicates, dead-lettered", M(["sh.events.publish_failed", "sh.events.duplicates", "sh.events.dead_lettered"]) +
          " | summarize value = sum(valueSum) by name", "tiles"),
        q("Saga progress for admissions (admitted -> billed -> notified -> discharged)", M(["sh.events.published", "sh.events.consumed"]) + f"""
| where {dim('event_type')} in ("PatientAdmitted", "PatientDischarged", "InvoiceGenerated")
| summarize value = sum(valueSum) by step = strcat({dim('event_type')}, " ", iff(name endswith "published", "published", strcat("consumed by ", {dim('service')})))
| order by step asc"""),
    ]),
    ("05-agents-llm", "5. Agents and LLM", "Tech lead, AI engineers", [
        q("Runs by agent and status", M(["sh.agent.runs"]) + f" | summarize runs = sum(valueSum) by agent = {dim('agent')}, status = {dim('status')}"),
        q("Agent duration p50 / p95 (from histogram buckets: avg and max)", M(["sh.agent.duration_ms"]) +
          f" | summarize avg_ms = round(sum(valueSum) / sum(valueCount), 0), max_ms = max(valueMax), runs = sum(valueCount) by agent = {dim('agent')}"),
        q("Guardrail blocks by rule", M(["sh.agent.guardrail_blocks"]) + f" | summarize blocks = sum(valueSum) by rule = {dim('rule')}, agent = {dim('agent')}"),
        q("Approvals and approval wait", M(["sh.agent.approvals", "sh.agent.approval_wait_ms"]) + f"""
| summarize approvals = sumif(valueSum, name == "sh.agent.approvals"), avg_wait_min = round(sumif(valueSum, name == "sh.agent.approval_wait_ms") / sumif(valueCount, name == "sh.agent.approval_wait_ms") / 60000, 1)
  by agent = {dim('agent')}"""),
        q("Tokens and estimated cost per agent per day (USD, gpt-4.1-mini list price)", M(["sh.llm.tokens"]) + f"""
| summarize tokens = sum(valueSum) by agent = {dim('agent')}, kind = {dim('kind')}, day = bin(timestamp, 1d)
| extend usd = tokens * iff(kind == "completion", 1.60, 0.40) / 1000000.0
| summarize tokens = sum(tokens), est_cost_usd = round(sum(usd), 4) by agent, day"""),
        q("Model latency and 429 (rate-limit) rate", M(["sh.llm.latency_ms", "sh.llm.calls", "sh.llm.errors"]) + """
| summarize avg_latency_ms = round(sumif(valueSum, name == "sh.llm.latency_ms") / sumif(valueCount, name == "sh.llm.latency_ms"), 0),
            calls = sumif(valueSum, name == "sh.llm.calls"), rate_limited = sumif(valueSum, name == "sh.llm.errors" and tostring(customDimensions.code) has "RateLimit")
| extend rate_429_pct = round(100.0 * rate_limited / calls, 2)""", "tiles"),
        q("RAG latency and empty-result rate", M(["sh.rag.queries", "sh.rag.latency_ms"]) + """
| summarize queries = sumif(valueSum, name == "sh.rag.queries"), empty = sumif(valueSum, name == "sh.rag.queries" and tostring(customDimensions.result) == "empty"),
            avg_latency_ms = round(sumif(valueSum, name == "sh.rag.latency_ms") / sumif(valueCount, name == "sh.rag.latency_ms"), 0)
| extend empty_rate_pct = round(100.0 * empty / queries, 1)""", "tiles"),
    ]),
    ("06-security-audit", "6. Security and Audit", "Security, compliance", [
        q("Failed logins and token errors", M(["sh.auth.failures"]) + f" | summarize failures = sum(valueSum) by reason = {dim('reason')}, bin(timestamp, {{TimeRange:grain}})", TC),
        q("403 by role and service", M(["sh.auth.forbidden"]) + f" | summarize forbidden = sum(valueSum) by role = {dim('role')}, service = {dim('service')} | order by forbidden desc"),
        q("Access to restricted records by role (audited reads of patient data)", f"""
traces | where {T} and {S} and tobool(customDimensions.audit) == true and isnotempty({dim('patient_ref')})
| summarize accesses = count(), patients = dcount({dim('patient_ref')}) by role = {dim('user_role')}, resource = {dim('resource')}, outcome = {dim('outcome')}
| order by accesses desc"""),
        q("After-hours access (20:00-07:00 local)", f"""
traces | where {T} and {S} and tobool(customDimensions.audit) == true
| extend hour = datetime_part("hour", datetime_utc_to_local(timestamp, "Asia/Kolkata"))
| where hour >= 20 or hour < 7
| summarize accesses = count() by role = {dim('user_role')}, resource = {dim('resource')}, hour"""),
        q("Unusual access volume (role-hours more than 3x the average)", f"""
traces | where {T} and {S} and tobool(customDimensions.audit) == true
| summarize n = count() by role = {dim('user_role')}, hour = bin(timestamp, 1h)
| join kind=inner (traces | where {T} and tobool(customDimensions.audit) == true | summarize n = count() by role = {dim('user_role')}, hour = bin(timestamp, 1h)
                   | summarize avg_n = avg(n) by role) on role
| where n > 3 * avg_n | project hour, role, n, avg_n"""),
        q("Audit-event volume", M(["sh.audit.events"]) + f" | summarize events = sum(valueSum) by action = {dim('action')}, outcome = {dim('outcome')}, bin(timestamp, {{TimeRange:grain}})", TC),
        q("PHI leak check - must return 0 rows", f"""
traces | where {T} and {S}
| where message matches regex @"\\+91-?\\d{{5}}" or message matches regex @"[\\w.]+@[\\w.]+\\.(com|in|org)"
| take 20"""),
    ]),
]


def params():
    return {"type": 9, "name": "parameters", "content": {"version": "KqlParameterItem/1.0", "style": "pills", "queryType": 0, "resourceType": AI,
        "parameters": [
            {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, "TimeRange")), "version": "KqlParameterItem/1.0", "name": "TimeRange", "label": "Time range",
             "type": 4, "isRequired": True, "value": {"durationMs": 3600000},
             "typeSettings": {"allowCustom": True, "selectableValues": [{"durationMs": d} for d in (900000, 3600000, 14400000, 43200000, 86400000, 604800000)]}},
            {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, "Service")), "version": "KqlParameterItem/1.0", "name": "Service", "label": "Service",
             "type": 2, "multiSelect": True, "quote": "'", "delimiter": ",", "isRequired": True, "queryType": 0, "resourceType": AI,
             "query": "union requests, traces | where timestamp {TimeRange} | distinct cloud_RoleName | where isnotempty(cloud_RoleName) | order by cloud_RoleName asc",
             "typeSettings": {"additionalResourceOptions": ["value::all"], "selectAllValue": "*", "showDefault": False},
             "defaultValue": "value::all", "value": ["value::all"]}]}}


def workbook(title, audience, panels):
    items = [{"type": 1, "name": "header", "content": {"json": f"## CityCare Smart Hospital - {title}\nAudience: {audience}. "
              "Filter with **Time range** and **Service** above. Synthetic data only; telemetry carries no PHI."}}, params()]
    for i, p in enumerate(panels):
        if p[0] == "md":
            items.append({"type": 1, "name": f"note{i}", "content": {"json": p[1]}})
            continue
        _, t, query, viz, width = p
        items.append({"type": 3, "name": f"q{i}", "customWidth": width, "content": {
            "version": "KqlItem/1.0", "query": query, "size": 0, "title": t, "timeContextFromParameter": "TimeRange",
            "queryType": 0, "resourceType": AI, "visualization": viz}})
    return {"version": "Notebook/1.0", "items": items, "fallbackResourceIds": [],
            "$schema": "https://github.com/Microsoft/Application-Insights-Workbooks/blob/master/schema/workbook.json"}


def arm_workbook(slug, title, wb):
    return {"$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#", "contentVersion": "1.0.0.0",
        "parameters": {
            "appInsightsResourceId": {"type": "string", "metadata": {"description": "Resource ID of the Application Insights component"}},
            "workbookDisplayName": {"type": "string", "defaultValue": f"Smart Hospital - {title}"},
            "location": {"type": "string", "defaultValue": "[resourceGroup().location]"}},
        "resources": [{"type": "Microsoft.Insights/workbooks", "apiVersion": "2022-04-01",
            "name": f"[guid(resourceGroup().id, '{slug}')]", "location": "[parameters('location')]", "kind": "shared",
            "properties": {"displayName": "[parameters('workbookDisplayName')]", "category": "workbook",
                           "sourceId": "[parameters('appInsightsResourceId')]", "serializedData": json.dumps(wb)}}],
        "outputs": {"workbookId": {"type": "string", "value": f"[resourceId('Microsoft.Insights/workbooks', guid(resourceGroup().id, '{slug}'))]"}}}


# ------------------------------------------------------------------ query pack (Log Analytics schema)
REFERENCE = [  # section 7.10, verbatim apart from the time window
    ("7.10-1 Failure rate per service", """AppRequests
| where TimeGenerated > ago(24h)
| summarize total = count(), failed = countif(Success == false) by bin(TimeGenerated, 15m), AppRoleName
| extend failure_rate = todouble(failed) / total
| render timechart"""),
    ("7.10-2 p95 latency by operation", """AppRequests
| where TimeGenerated > ago(6h)
| summarize p95_ms = percentile(DurationMs, 95), calls = count() by AppRoleName, Name
| top 15 by p95_ms desc"""),
    ("7.10-3 Follow one business flow across services", """// replace the correlation id with the one shown in the UI toast / X-Correlation-ID header
AppTraces
| where tostring(Properties.correlation_id) == 'c-8841'
| project TimeGenerated, AppRoleName, SeverityLevel, Message
| order by TimeGenerated asc"""),
    ("7.10-4 Agent runs, blocks and approvals", """AppMetrics
| where Name in ('sh.agent.runs', 'sh.agent.guardrail_blocks', 'sh.agent.approvals')
| summarize total = sum(Sum) by Name, agent = tostring(Properties.agent), bin(TimeGenerated, 1h)"""),
    ("7.10-5 Forbidden access attempts by role", """AppTraces
| where Message has 'access.denied' and TimeGenerated > ago(24h)
| summarize attempts = count() by tostring(Properties.user_role), AppRoleName
| order by attempts desc"""),
    ("7.10-6 Service Bus dead-letter messages", """// platform metric (Service Bus mode); in local-broker mode use the sh.broker.dlq custom metric instead
AzureMetrics
| where ResourceProvider == 'MICROSOFT.SERVICEBUS' and MetricName == 'DeadletteredMessages'
| summarize max_dead = max(Maximum) by bin(TimeGenerated, 5m), Resource"""),
]
OWN = [
    ("Own-1 Slowest endpoints vs 800 ms SLO", """AppRequests
| where TimeGenerated > ago(1h)
| summarize calls = count(), p50 = percentile(DurationMs, 50), p95 = percentile(DurationMs, 95) by AppRoleName, Name
| where p95 > 800
| order by p95 desc"""),
    ("Own-2 Admission saga progress", """AppMetrics
| where TimeGenerated > ago(24h) and Name in ('sh.events.published', 'sh.events.consumed')
| where tostring(Properties.event_type) in ('PatientAdmitted', 'InvoiceGenerated', 'PatientDischarged')
| summarize n = sum(Sum) by step = strcat(tostring(Properties.event_type), iff(Name endswith 'published', ' published', strcat(' consumed by ', tostring(Properties.service))))
| order by step asc"""),
    ("Own-3 Approvals waiting (AI drafts requested but not yet approved, rejected or expired)", """AppMetrics
| where TimeGenerated > ago(24h) and Name == 'sh.agent.approvals'
| extend agent = tostring(Properties.agent), outcome = tostring(Properties.outcome)
| summarize requested = sumif(Sum, outcome == 'requested'), decided = sumif(Sum, outcome in ('approved', 'rejected', 'expired')) by agent
| extend waiting = requested - decided
| order by waiting desc"""),
    ("Own-4 What failed in the last hour, where and why", """AppTraces
| where TimeGenerated > ago(1h) and SeverityLevel >= 3
| summarize errors = count(), example = any(Message), last_seen = max(TimeGenerated) by AppRoleName, error_code = tostring(Properties.error_code)
| order by errors desc"""),
    ("Own-5 Critical lab alerts acknowledged late (> 5 min)", """AppMetrics
| where TimeGenerated > ago(24h) and Name == 'sh.lab.critical_ack_ms'
| summarize alerts = sum(ItemCount), late = sumif(ItemCount, Max > 300000), worst_ack_s = max(Max) / 1000 by bin(TimeGenerated, 1h)"""),
    ("Own-6 LLM tokens and estimated cost per agent per day", """AppMetrics
| where TimeGenerated > ago(7d) and Name == 'sh.llm.tokens'
| extend agent = tostring(Properties.agent), kind = tostring(Properties.kind)
| summarize tokens = sum(Sum) by agent, kind, day = bin(TimeGenerated, 1d)
| extend est_usd = tokens * iff(kind == 'completion', 1.60, 0.40) / 1e6
| summarize tokens = sum(tokens), est_usd = round(sum(est_usd), 4) by agent, day"""),
    ("Own-7 Dead-lettered events and failed notifications to re-drive", """AppTraces
| where TimeGenerated > ago(24h) and (Message contains 'event.dead_lettered' or Message contains 'notification.failed' or Message contains 'approval.expired')
| project TimeGenerated, AppRoleName, Message, event_type = tostring(Properties.event_type), error_code = tostring(Properties.error_code), correlation_id = tostring(Properties.correlation_id)
| order by TimeGenerated desc"""),
    ("Own-8 PHI leak check (must be empty)", """AppTraces
| where TimeGenerated > ago(24h)
| where Message matches regex @'\\+91-?\\d{5}' or Message matches regex @'[\\w.]+@[\\w.]+\\.(com|in|org)'
| take 20"""),
]


def query_pack():
    res = [{"type": "Microsoft.OperationalInsights/queryPacks", "apiVersion": "2019-09-01", "name": "[parameters('queryPackName')]",
            "location": "[parameters('location')]", "properties": {}}]
    for title, body in REFERENCE + OWN:
        res.append({"type": "Microsoft.OperationalInsights/queryPacks/queries", "apiVersion": "2019-09-01",
            "name": f"[concat(parameters('queryPackName'), '/', guid('{title}'))]",
            "dependsOn": ["[resourceId('Microsoft.OperationalInsights/queryPacks', parameters('queryPackName'))]"],
            "properties": {"displayName": title, "body": body, "description": "Smart Hospital - " + ("reference query (section 7.10)" if title.startswith("7.10") else "own query"),
                           "related": {"categories": ["applications", "monitor"], "resourceTypes": ["microsoft.insights/components", "microsoft.operationalinsights/workspaces"]},
                           "tags": {"labels": ["smart-hospital"]}}})
    return {"$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#", "contentVersion": "1.0.0.0",
            "parameters": {"queryPackName": {"type": "string", "defaultValue": "qp-smart-hospital"},
                           "location": {"type": "string", "defaultValue": "[resourceGroup().location]"}},
            "resources": res}


if __name__ == "__main__":
    out = HERE / "workbooks"
    out.mkdir(exist_ok=True)
    for slug, title, audience, panels in DASHBOARDS:
        (out / f"{slug}.json").write_text(json.dumps(arm_workbook(slug, title, workbook(title, audience, panels)), indent=1))
        print(f"workbooks/{slug}.json  {sum(p[0] == 'q' for p in panels)} queries")
    (HERE / "querypack.json").write_text(json.dumps(query_pack(), indent=1))
    print(f"querypack.json  {len(REFERENCE)} reference + {len(OWN)} own queries")
