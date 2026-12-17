# Error catalogue

Every API error has the same shape: `{"error": {"code", "message", "correlation_id"}}`. Messages never contain patient data, and validation errors never echo input values.

| Code | HTTP | Meaning | User sees | Operator action |
|---|---|---|---|---|
| `AUTH_INVALID` | 401 | Missing, expired or forged token | "Session expired - sign in again" | Spike: check `sh.auth.failures` (RB-06) |
| `AUTH_FORBIDDEN` | 403 | Role not allowed, or patient accessing another patient's data | "You do not have permission" | Audited; review in Security & audit |
| `RATE_LIMITED` | 429 | Gateway rate limit (600/min, login 30/min) | "Too many requests" | Check for abuse (RB-06) |
| `VALIDATION_ERROR` | 422 | Request failed schema validation | Field-level message | Usually a client bug |
| `NOT_FOUND` | 404 | Resource doesn't exist | "Not found" | - |
| `DB_CONFLICT` | 409 | Lost a race (slot, bed); unique constraint protected it | "That slot was just taken" | Expected under load (T1) |
| `SLOT_UNAVAILABLE` | 409 | Slot not free or in the past | "Pick another slot" | - |
| `NO_BED` | 409 | No free bed in the requested ward | "No beds available" | Surge, see the ops brief |
| `DUPLICATE_PATIENT` | 409 | Same name + DOB + phone already registered | Existing patient id | - |
| `INVALID_STATE` | 409 | Action not allowed in the current workflow state | Explains the state | - |
| `OUT_OF_STOCK` | 409 | Not enough stock to dispense | "Out of stock" | Restock |
| `NOTHING_TO_BILL` | 409 | No unbilled charges for the patient | - | - |
| `CLAIM_NOT_READY` | 409 | Pre-check failed; documents missing | Findings list | - |
| `CONFIRMATION_REQUIRED` | 400 | Override or reject needs a reason, or the agent needs a yes | Prompt for reason | - |
| `DEP_TIMEOUT` / `DEP_UNAVAILABLE` / `DEP_ERROR` | 503/504 | Downstream service slow or down; the circuit breaker may be open | "Temporarily unavailable, try again" | RB-02 / RB-04 |
| `INTERNAL_ERROR` | 500 | Unhandled error (details only in logs) | Generic message + correlation id | Search logs by correlation id |
| `GUARDRAIL_BLOCKED` | 200 (status=blocked) | Prompt injection, diagnosis request, cross-patient request, or red flag escalation | Safe refusal / emergency advice | RB-06 if spiking |
| `APPROVAL_EXPIRED` | 409 | Human approval not decided within `APPROVAL_TIMEOUT_MIN` | "Draft expired - regenerate" | - |
| `LLM_ERROR` / `LLM_RATE_LIMIT` / `LLM_BUDGET` | (internal) | Model call failed, throttled or over budget; fallback used | Normal answer (rule-based) | RB-05 |

## Event / messaging codes (logs only)

| Code | Meaning | Action |
|---|---|---|
| `EVENT_PUBLISH_FAILED` | Outbox relay could not publish; it will retry | Watch the backlog (RB-03) |
| `EVENT_INVALID` | Consumer rejected the envelope (schema); dead-lettered immediately | Fix the producer, then discard |
| `EVENT_CONSUME_FAILED` | Consumer threw; redelivered up to `MAX_DELIVERY_COUNT` (5) | Fix, then replay |
| `EVENT_DEAD_LETTER` | Moved to the DLQ | RB-03 |
| `CRITICAL_ALERT_LATE` | Critical lab value not acknowledged within 300 s | RB-01 (Sev 0) |
| `NOTIFY_FAILED` | Notification provider failed after retries; now in failed work | RB-07 |
