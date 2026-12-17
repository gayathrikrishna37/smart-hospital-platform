"""Generates monitoring/elk/kibana-objects.ndjson: data view + saved searches + a dashboard (imported by setup.sh)."""
import json
from pathlib import Path

DV = "smart-hospital-logs"
COLS = ["compose_service", "app.level", "app.event", "app.error_code", "app.correlation_id"]
SEARCHES = [
    ("sh-all", "Smart Hospital - all service logs", "app.event:*"),
    ("sh-errors", "Errors and warnings (what failed, where, why)", "app.level:(ERROR or WARNING or CRITICAL)"),
    ("sh-security", "Security - access denied and audit events", 'app.event:"access.denied" or app.audit:true'),
    ("sh-messaging", "Messaging failures - dead-lettered, consume/publish failed, notifications", 'app.event:("event.dead_lettered" or "event.consume_failed" or "event.publish_failed" or "notification.failed" or "outbox.relay_error")'),
    ("sh-agents", "AI agents and LLM", 'compose_service:"agents" or app.event:(llm.* or agent.* or approval.*)'),
    ("sh-trace", "Follow one request - set app.correlation_id", 'app.correlation_id:"c-REPLACE"'),
]
objs = [{"type": "index-pattern", "id": DV, "attributes": {"title": "filebeat-*", "timeFieldName": "@timestamp", "name": "Smart Hospital logs"}, "references": []}]
for sid, title, query in SEARCHES:
    ssj = {"query": {"query": query, "language": "kuery"}, "filter": [], "indexRefName": "kibanaSavedObjectMeta.searchSourceJSON.index"}
    objs.append({"type": "search", "id": sid, "attributes": {"title": title, "columns": COLS, "sort": [["@timestamp", "desc"]],
                 "kibanaSavedObjectMeta": {"searchSourceJSON": json.dumps(ssj)}},
                 "references": [{"name": "kibanaSavedObjectMeta.searchSourceJSON.index", "type": "index-pattern", "id": DV}]})
panels, refs = [], []
for i, (sid, _, _) in enumerate(SEARCHES[1:5]):
    panels.append({"panelIndex": str(i + 1), "gridData": {"x": (i % 2) * 24, "y": (i // 2) * 15, "w": 24, "h": 15, "i": str(i + 1)},
                   "type": "search", "panelRefName": f"panel_{i}", "embeddableConfig": {}, "version": "8.17.0"})
    refs.append({"name": f"panel_{i}", "type": "search", "id": sid})
objs.append({"type": "dashboard", "id": "sh-logs-dashboard", "attributes": {
    "title": "Smart Hospital - Logs overview", "description": "Errors, security, messaging failures and AI agent logs across all services",
    "panelsJSON": json.dumps(panels), "optionsJSON": json.dumps({"useMargins": True, "hidePanelTitles": False}),
    "timeRestore": True, "timeFrom": "now-1h", "timeTo": "now",
    "kibanaSavedObjectMeta": {"searchSourceJSON": json.dumps({"query": {"query": "", "language": "kuery"}, "filter": []})}},
    "references": refs})
Path(__file__).with_name("kibana-objects.ndjson").write_text("\n".join(json.dumps(o) for o in objs) + "\n")
print("wrote", len(objs), "saved objects")
