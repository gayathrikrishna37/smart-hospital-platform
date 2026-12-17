# CityCare Smart Hospital: on-call runbook

Synthetic data only. Never paste patient details into tickets or chat. Use the **correlation id** (every error response and log line carries one) and the hashed **patient_ref**.

## SLOs

| SLO | Target | Measured by | Alert |
|---|---|---|---|
| API availability (gateway, non-5xx) | 99.5% / 30 days | `requests` 5xx ratio | `sh-gateway-5xx-rate` |
| API latency | p95 < 800 ms | `requests` duration | `sh-p95-latency` |
| Critical lab value acknowledged | 100% within 5 min | `sh.lab.critical_ack_ms`, `critical.alert.late` log | `sh-critical-lab-ack-late` (Sev 0) |
| Event delivery | 0 critical events in DLQ; outbox backlog < 50 | `sh.events.dead_lettered`, `sh.outbox.backlog` | `sh-dlq-critical-event`, `sh-outbox-backlog` |
| Booking | p95 < 2 s, zero double bookings | `sh.booking.latency_ms`, `sh.appointments.conflicts` (409s are correct behaviour) | - |
| AI agents | answers grounded with sources; 0 diagnoses | `sh.agent.guardrail_blocks`, approvals | `sh-llm-errors`, `sh-guardrail-spike` |

## First 5 minutes (any alert)
1. Open the SRE console at `https://<gateway>/#/portal/platform` (user `sre`) or the Azure workbook *CityCare Smart Hospital*.
2. Check **Service health**: is a service down? Then go to **Messaging**: are DLQ or backlog rising?
3. Take the correlation id from the alert or the user's error toast. Search it in **Logs explorer**, or run query 3 in `monitoring/queries/3_messaging.kql`.
4. Patient safety first. If the critical-alert path is affected (lab, broker, notification), phone the ward and lab with the manual escalation sheet **before** debugging.

## RB-01: critical lab value not acknowledged (Sev 0)
- **Signal:** `critical.alert.late` (CRITICAL log) or the critical-alert SLO tile is below 100%.
- **Act now:** call the ordering doctor or duty consultant. The alert id is in the lab console under *Critical alerts*; it holds no patient name, so look the patient up in the lab console.
- **Diagnose:**
  - Did the `CriticalLabValueDetected` event reach `notification` and `agents`? Check the Messaging subscriptions (active/DLQ).
  - Did the notification provider fail? Check `sh.notifications.failed` and the failed-work list.
- **Fix:**
  1. Replay any DLQ messages.
  2. Redrive failed notification work (Incident drills, then *Failed work*).
  3. If the provider is down, switch to the phone protocol.

## RB-02: service down / 5xx spike
- **Diagnose:**
  - Platform health tiles; `az containerapp logs show -g <rg> -n sh-<service> --tail 100`.
  - Look at the revision status: `az containerapp revision list -g <rg> -n sh-<service> -o table`.
- **Mitigate:**
  - Restart with `az containerapp revision restart ...`.
  - If a bad image, roll back with `az containerapp update --image <previous tag>`.
- **Why there is no data loss:** each service writes events to its **outbox** first, and the broker or Service Bus keeps messages until the consumer is back. Watch the backlog drain after recovery.

## RB-03: DLQ growing / outbox backlog
- **Diagnose:** Messaging, then *Dead-letter queue*. The reason column holds the error code (`EVENT_INVALID` = bad schema, `EVENT_CONSUME_FAILED` = consumer error after 5 attempts).
- **Invalid schema:** fix the producer, then **Discard** the message (audited).
- **Transient failure:** fix the consumer, then **Replay**. Consumers are idempotent (a `processed_events` table), so a replay never double-applies.
- **Outbox backlog > 50:** the publisher can't reach the bus. Check `SERVICEBUS_CONNECTION_STRING` / `BROKER_URL` and the namespace health.
- **With Azure Service Bus:** use Service Bus Explorer, then the subscription's dead-letter tab. Resubmit or delete there.

## RB-04: latency above SLO
- **Diagnose:**
  - *API & dependencies* shows the slowest routes and circuit-breaker opens.
  - Check `dependencies` for one slow downstream service.
- **Mitigate:**
  - Scale out: `az containerapp update --max-replicas 5`. This needs Postgres; SQLite services stay at 1 replica.
  - Remove `FAULT_DELAY_MS` if a drill was left on.

## RB-05: model / LLM failures
- **What users see:** agents fall back to deterministic rules. The UI keeps working, with less fluent wording.
- **Diagnose:**
  - `sh.llm.errors` by code: `LLM_RATE_LIMIT` (429), `LLM_BUDGET` (daily token budget reached), `LLM_ERROR`.
  - Check the Foundry deployment quota.
- **Mitigate:** raise TPM quota or `DAILY_TOKEN_BUDGET`, or leave the agents on the fallback.

## RB-06: security (auth failures, injection spike, denied access)
- **Diagnose:** *Security & audit*. Filter on *Denied*, group by role or resource.
- **Brute force:** login is rate-limited (30/min/IP). Block the IP at ingress if it persists.
- **Insider misuse:** disable the account (Users & roles), keep the audit trail, and inform the privacy officer.
- **Prompt injection:** blocked by the input guardrail; no action unless the blocks come with odd tool calls in `/v1/runs`.

## RB-07: notifications failing
- Failed sends retry with backoff, then land in **failed work**. Redrive once the provider recovers.
- Reminders are idempotent (`dedup_key`), so a redrive never sends twice.

## Fault-injection drills (run quarterly; record the results)

| # | Drill | How | Expected |
|---|---|---|---|
| 1 | Service down | Stop the `lab` app (or kill its process locally) | Health shows red, lab events queue, nothing is lost on restart, alert fires |
| 2 | Slow dependency | `FAULT_DELAY_MS=1500` on `pharmacy` | p95 alert; the breaker opens on callers; the UI shows a friendly error with correlation id |
| 3 | Provider failure | `MOCK_PROVIDER_FAILURE_RATE=0.6` on `notification` | Retries, then failed work, then redrive |
| 4 | Missed critical ack | Enter K = 7.0 and don't acknowledge for 5 min | `critical.alert.late`, Sev 0 alert, SLO tile drops |
| 5 | Malformed event | SRE console, *Incident drills*, *Inject malformed event* | Message goes to the DLQ, alert fires, discard or replay from Messaging |
