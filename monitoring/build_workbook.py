"""Builds monitoring/workbook.json (Azure Monitor Workbook) from the KQL files: one tab per dashboard.
Import: Azure portal > Application Insights > Workbooks > New > Advanced editor > paste > Apply."""
import json
import re
from pathlib import Path

HERE = Path(__file__).parent
tabs, items = [], []
for i, f in enumerate(sorted((HERE / "queries").glob("*.kql"))):
    text = f.read_text()
    title = re.search(r"Dashboard \d: ([^=]+)", text).group(1).strip()
    tab = f"tab{i}"
    tabs.append({"id": tab, "cellValue": "tab", "linkTarget": "parameter", "linkLabel": title, "subTarget": tab, "style": "link"})
    group = []
    for j, block in enumerate(q for q in re.split(r";\s*\n", text) if q.strip()):
        comment = " ".join(re.findall(r"^//\s*(.+)$", block, re.M)).replace("=====", "").strip() or title
        query = "\n".join(l for l in block.splitlines() if not l.strip().startswith("//")).strip()
        if not query or "REPLACE_ME" in query:
            continue
        viz = "timechart" if "bin(timestamp" in query else "table"
        group.append({"type": 3, "name": f"{tab}-q{j}", "content": {
            "version": "KqlItem/1.0", "query": query, "size": 0, "title": comment[:120],
            "queryType": 0, "resourceType": "microsoft.insights/components", "visualization": viz,
            "timeContext": {"durationMs": 86400000}}, "customWidth": "50"})
    items.append({"type": 12, "name": tab, "content": {"version": "NotebookGroup/1.0", "groupType": "editable", "items": group},
                  "conditionalVisibility": {"parameterName": "tab", "comparison": "isEqualTo", "value": tab}})
wb = {"version": "Notebook/1.0", "items": [
    {"type": 1, "content": {"json": "# CityCare Smart Hospital - operations workbook\nSynthetic data only. Telemetry carries no names, contact details, clinical text or lab values."}},
    {"type": 11, "content": {"version": "LinkItem/1.0", "style": "tabs", "links": tabs}}] + items,
    "fallbackResourceIds": [], "$schema": "https://github.com/Microsoft/Application-Insights-Workbooks/blob/master/schema/workbook.json"}
(HERE / "workbook.json").write_text(json.dumps(wb, indent=1))
print("wrote workbook.json with", sum(len(i["content"]["items"]) for i in items), "queries in", len(tabs), "tabs")
