#!/usr/bin/env bash
# Create the action group + log alert rules on Application Insights.
# Usage: RG=rg-smart-hospital APPI=appi-smart-hospital ONCALL_EMAIL=oncall@example.com bash infra/monitoring/alerts.sh
set -euo pipefail
: "${RG:?}" "${APPI:?}" "${ONCALL_EMAIL:?}"
SCOPE=$(az monitor app-insights component show -g "$RG" -a "$APPI" --query id -o tsv)
az monitor action-group create -g "$RG" -n ag-sh-oncall --short-name shoncall --action email oncall "$ONCALL_EMAIL" -o none
AG=$(az monitor action-group show -g "$RG" -n ag-sh-oncall --query id -o tsv)

rule() { # name severity window(min) query threshold description
  az monitor scheduled-query create -g "$RG" -n "$1" --scopes "$SCOPE" --severity "$2" \
    --window-size "${3}m" --evaluation-frequency 5m --action-groups "$AG" --description "$6" \
    --condition "count 'Q' > $5" --condition-query Q="$4" -o none && echo "  alert: $1"
}
# SEV 0-1: patient safety
rule sh-critical-lab-ack-late 0 10 "traces | where customDimensions.event == 'critical.alert.late'" 0 \
  "A critical lab value was not acknowledged within 5 minutes. Runbook: RB-01"
rule sh-dlq-critical-event 1 10 "traces | where customDimensions.event == 'event.dead_lettered' and customDimensions.event_type in ('CriticalLabValueDetected','PrescriptionIssued')" 0 \
  "A clinically critical event was dead-lettered. Runbook: RB-03"
# SEV 2: availability / latency SLOs
rule sh-gateway-5xx-rate 2 15 "requests | where cloud_RoleName == 'gateway-service' | summarize t=count(), b=countif(toint(resultCode)>=500) | where t > 50 and 100.0*b/t > 2" 0 \
  "Gateway 5xx rate above 2% (SLO 99.5%). Runbook: RB-02"
rule sh-p95-latency 2 15 "requests | summarize p95=percentile(duration,95) by cloud_RoleName | where p95 > 800" 0 \
  "p95 latency above 800 ms. Runbook: RB-04"
rule sh-service-down 1 5 "requests | where name has '/ready' | summarize by cloud_RoleName | count | where Count < 13" 0 \
  "A service stopped reporting readiness. Runbook: RB-02"
rule sh-dead-letters 2 15 "traces | where customDimensions.event == 'event.dead_lettered'" 0 \
  "Messages are going to the DLQ. Runbook: RB-03"
rule sh-outbox-backlog 2 15 "customMetrics | where name == 'sh.outbox.backlog' | summarize v=max(value) | where v > 50" 0 \
  "Outbox backlog growing - publisher cannot reach the bus. Runbook: RB-03"
# SEV 3: AI and security
rule sh-llm-errors 3 15 "customMetrics | where name == 'sh.llm.errors' | summarize v=sum(valueSum) | where v > 10" 0 \
  "Model calls failing - agents are on fallback. Runbook: RB-05"
rule sh-guardrail-spike 3 15 "customMetrics | where name == 'sh.agent.guardrail_blocks' and customDimensions.rule == 'prompt_injection' | summarize v=sum(valueSum) | where v > 20" 0 \
  "Spike in prompt-injection attempts. Runbook: RB-06"
rule sh-auth-failures 3 15 "customMetrics | where name == 'sh.auth.failures' | summarize v=sum(valueSum) | where v > 50" 0 \
  "Many failed sign-ins / invalid tokens. Runbook: RB-06"
rule sh-notifications-failing 3 30 "customMetrics | where name == 'sh.notifications.failed' | summarize v=sum(valueSum) | where v > 20" 0 \
  "Notification provider failing; reminders may be missed. Runbook: RB-07"
