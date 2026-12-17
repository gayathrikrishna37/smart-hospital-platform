"""Event catalogue (section 4.2): event type -> consuming services (one subscription each)."""

SUBSCRIPTIONS: dict[str, list[str]] = {
    "PatientRegistered": ["billing", "emr", "notification"],
    "AppointmentBooked": ["notification", "doctor_staff"],
    "AppointmentRescheduled": ["notification", "doctor_staff"],
    "AppointmentCancelled": ["notification", "doctor_staff"],
    "PatientCheckedIn": ["emr"],
    "LabOrdered": ["lab"],
    "LabResultReady": ["emr", "notification", "agents", "billing"],
    "CriticalLabValueDetected": ["notification", "agents"],
    "PrescriptionIssued": ["pharmacy", "agents"],
    "MedicationDispensed": ["billing", "emr"],
    "StockBelowReorderLevel": ["notification"],
    "EncounterClosed": ["billing"],
    "PatientAdmitted": ["billing", "emr", "notification"],
    "PatientDischarged": ["billing", "emr", "notification"],
    "AdmissionCancelled": ["billing"],
    "InvoiceGenerated": ["notification"],
    "PaymentReceived": ["notification"],
}

CRITICAL_EVENTS = {"LabOrdered", "LabResultReady", "CriticalLabValueDetected", "PrescriptionIssued"}


def subscribers(event_type: str) -> list[str]:
    return SUBSCRIPTIONS.get(event_type, [])


def all_subscriptions() -> dict[str, list[str]]:
    """service -> event types (used to create Service Bus subscriptions with SQL filters)."""
    out: dict[str, list[str]] = {}
    for et, svcs in SUBSCRIPTIONS.items():
        for s in svcs:
            out.setdefault(s, []).append(et)
    return out
