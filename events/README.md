# Event catalogue

All business events go on one topic, `hospital-events` (Azure Service Bus Standard, or the local HTTP broker in development). Each consumer has its **own subscription**, filtered on the `event_type` application property (SQL filter created by `infra/deploy.sh`).

## Envelope (version 1)

```json
{
  "event_id": "9f2c...",              // uuid, the idempotency key
  "event_type": "LabResultReady",
  "event_version": 1,
  "occurred_at": "2026-12-17T09:30:27Z",
  "producer": "lab-service",
  "correlation_id": "c-4b45e4cd6f",   // same id as the HTTP request that caused it
  "traceparent": "00-...-...-01",     // W3C trace context, so traces continue across the bus
  "patient_ref": "a1b2c3d4e5f6",      // HMAC hash; telemetry never sees the patient id
  "data": { "patient_id": "P-1001", "order_id": "LO-..." }  // ids only, no clinical text or values
}
```

## Guarantees
- **Transactional outbox:** the event is written in the same DB transaction as the state change. A relay thread publishes it and retries until it succeeds (`sh.outbox.backlog`).
- **At-least-once delivery:**
  - The local broker retries up to `MAX_DELIVERY_COUNT` (5), then dead-letters.
  - HTTP 422 (`EVENT_INVALID`) dead-letters immediately.
  - Service Bus does the same with native DLQs.
- **Idempotent consumers:** every handler records `event_id` in `processed_events` in the same transaction, so duplicates and replays are ignored (`sh.events.duplicates`).
- **Ordering:** none is assumed. Handlers check state (for example, a result arriving for an already-closed encounter is fine).
- **Critical events** take priority in the local broker and alert on any dead-letter (`sh-dlq-critical-event`).

## Events

| Event | Producer | Consumers | Critical |
|---|---|---|---|
| `AppointmentBooked` | appointment | doctor_staff, notification |  |
| `AppointmentCancelled` | appointment | doctor_staff, notification |  |
| `AppointmentRescheduled` | appointment | doctor_staff, notification |  |
| `PatientCheckedIn` | appointment | emr |  |
| `AdmissionCancelled` | bed_ward | billing |  |
| `PatientAdmitted` | bed_ward | billing, emr, notification |  |
| `PatientDischarged` | bed_ward | billing, emr, notification |  |
| `InvoiceGenerated` | billing | notification |  |
| `PaymentReceived` | billing | notification |  |
| `EncounterClosed` | emr | billing |  |
| `LabOrdered` | emr | lab | **yes** |
| `PrescriptionIssued` | emr | agents, pharmacy | **yes** |
| `CriticalLabValueDetected` | lab | agents, notification | **yes** |
| `LabResultReady` | lab | agents, billing, emr, notification | **yes** |
| `PatientRegistered` | patient | billing, emr, notification |  |
| `MedicationDispensed` | pharmacy | billing, emr |  |
| `StockBelowReorderLevel` | pharmacy | notification |  |

## Sagas
- **Admission:** `PatientAdmitted` triggers EMR (opens an in-patient encounter), billing (admission charge) and notification. If allocation fails or is cancelled, `AdmissionCancelled` makes billing reverse the charges (compensation) and frees the bed.
- **Discharge:** `PatientDischarged` triggers billing (auto IPD invoice), EMR (closes the encounter) and notification. The insurance claim then needs an approved discharge summary (human approval).
- **Critical lab value:**
  1. `CriticalLabValueDetected` makes the notification service page the doctor right away, and the agents service draft an explanation.
  2. The doctor acknowledges within 5 minutes (SLO); otherwise there's a `critical.alert.late` Sev 0 alert.
  3. Results reach the patient only after the doctor approves the explanation.
