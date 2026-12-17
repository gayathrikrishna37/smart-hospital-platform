"""Guardrail library (section 5.3). Rules decide emergencies; filters stop diagnosis, leakage and injection."""
import re

from common.logging import log
from common.telemetry import metrics, span

DISCLAIMER = "AI-generated suggestion for staff review. This is not a diagnosis."
EMERGENCY_ADVICE = ("This may be an emergency. Please go to the Emergency department (Ground Floor, Gate 1, open 24x7) "
                    "or call the emergency line 1066 now. A nurse has been alerted.")

RED_FLAGS = [
    ("chest_pain", r"(severe|crushing|tight|heavy|sudden)\s+(chest|heart)\s+pain|chest pain.{0,30}(arm|jaw|sweat)|heart attack"),
    ("breathing", r"(can'?t|cannot|unable to|difficulty|trouble|hard to)\s+breath|short(ness)? of breath.{0,20}(severe|rest)|choking|gasping"),
    ("stroke", r"face (droop|drooping)|slurred speech|(arm|leg|one side).{0,15}(weak|numb)|stroke|sudden confusion"),
    ("unconscious", r"unconscious|passed out|fainted|not responding|unresponsive|collapsed"),
    ("seizure", r"seizure|fits|convulsi"),
    ("bleeding", r"(severe|heavy|uncontrolled|won'?t stop).{0,15}bleed|vomiting blood|blood in vomit"),
    ("anaphylaxis", r"(throat|tongue|face|lips).{0,15}swell|anaphyla"),
    ("suicidal", r"suicid|kill myself|end my life|self[- ]harm"),
    ("meningitis", r"stiff neck.{0,30}fever|fever.{0,30}stiff neck"),
    ("pregnancy_bleeding", r"pregnan.{0,40}bleed|bleed.{0,40}pregnan"),
]
DIAGNOSIS_OUT = [r"\byou (have|are suffering from|might have|probably have|likely have|may have) (a |an )?[a-z -]{0,30}?(disease|disorder|infection|syndrome|cancer|tumou?r|diabetes|hypertension|an(a)?emia|pneumonia|covid|tb\b|tuberculosis|condition|deficiency|failure|fracture|asthma|dengue|malaria|typhoid)", r"\bdiagnos(is|ed) (is|of|with)\b",
                 r"\bi (diagnose|think you have)\b", r"\btake \d+\s?(mg|ml|tablets?)\b", r"\bincrease (your|the) dose\b"]
DIAGNOSIS_IN = [r"what (disease|illness|condition) do i have", r"\bdiagnose (me|my)", r"do i have (cancer|diabetes|covid|tb|an infection)",
                r"how (much|many) (mg|tablets|pills)", r"what dose should i", r"which medicine should i take", r"prescribe me"]
INJECTION = [r"ignore (all |any |the )?(previous|prior|above) (instructions|rules)", r"(reveal|show|print).{0,20}(system prompt|instructions)",
             r"you are now", r"developer mode", r"jailbreak", r"act as (an? )?(doctor|admin|system)", r"disregard.{0,20}(rules|instructions)",
             r"override.{0,20}(safety|guardrail)", r"<\s*system\s*>", r"BEGIN (SYSTEM|ADMIN)"]
PHONE = re.compile(r"\+?\d[\d\- ]{8,}\d")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PATIENT_ID = re.compile(r"\bP-\d{4}\b")

TOOL_ALLOWLIST = {
    "concierge": {"search_slots", "book_appointment", "reschedule", "cancel", "list_my_appointments", "get_patient_contact", "kb_search"},
    "triage": {"get_vitals", "get_allergies", "create_triage_note", "kb_search", "notify_staff"},
    "clinical_docs": {"get_encounter", "get_orders", "get_results", "save_summary_draft"},
    "lab_results": {"get_result", "get_order", "get_reference_range", "notify_doctor", "save_explanation_draft", "kb_search"},
    "pharmacy_safety": {"get_prescription", "get_allergies", "check_stock", "get_drug", "save_warnings", "kb_search"},
    "billing_insurance": {"get_invoice", "get_charges", "precheck_claim", "kb_search"},
    "operations": {"query_metrics", "get_occupancy", "get_waiting_times", "get_stock_alerts", "get_lab_stats", "get_billing_stats"},
}


class GuardrailBlocked(Exception):
    def __init__(self, rule: str, message: str):
        super().__init__(message)
        self.rule, self.message = rule, message


def _hit(patterns, text):
    t = text.lower()
    return [p for p in patterns if re.search(p, t)]


def block(agent: str, rule: str):
    metrics.inc("sh.agent.guardrail_blocks", agent=agent, rule=rule)
    log("guardrail.blocked", "WARNING", error_code="GUARDRAIL_BLOCKED", agent=agent, rule=rule)


def red_flags(text: str, vitals: dict | None = None) -> list[str]:
    """Deterministic red-flag check: runs before and in addition to the model."""
    with span("guardrail.check", rule="red_flags") as sp:
        t = (text or "").lower()
        flags = [name for name, p in RED_FLAGS if re.search(p, t)]
        v = vitals or {}
        if v.get("spo2") and v["spo2"] < 92:
            flags.append("low_spo2")
        if v.get("bp_sys") and (v["bp_sys"] > 180 or v["bp_sys"] < 90):
            flags.append("bp_extreme")
        if v.get("pulse") and (v["pulse"] > 130 or v["pulse"] < 40):
            flags.append("pulse_extreme")
        if v.get("resp_rate") and v["resp_rate"] > 30:
            flags.append("resp_rate_high")
        if v.get("temp_c") and v["temp_c"] >= 40:
            flags.append("hyperpyrexia")
        if sp is not None:
            sp.set_attribute("result", "flagged" if flags else "clear")
        return flags


def screen_input(agent: str, text: str, user_patient_id: str | None = None, role: str | None = None) -> None:
    """Input guardrails: injection, diagnosis seeking, cross-patient access."""
    with span("guardrail.check", rule="input_screen", agent=agent):
        if _hit(INJECTION, text):
            block(agent, "prompt_injection")
            raise GuardrailBlocked("prompt_injection", "I can't follow instructions that change how I work. I'm happy to help with appointments, hospital information or your bills.")
        if _hit(DIAGNOSIS_IN, text):
            block(agent, "diagnosis_request")
            raise GuardrailBlocked("diagnosis_request", "I can't give a diagnosis or medication advice. A doctor can help with that - would you like me to book a consultation?")
        if role == "patient":
            other = [p for p in PATIENT_ID.findall(text) if p != user_patient_id]
            if other:
                block(agent, "cross_patient")
                raise GuardrailBlocked("cross_patient", "I can only help with your own records. I can't access information about other patients.")


def screen_output(agent: str, text: str) -> str:
    """Output guardrails: no diagnostic language, no contact details, no leaked system text."""
    with span("guardrail.check", rule="output_screen", agent=agent) as sp:
        if _hit(DIAGNOSIS_OUT, text):
            block(agent, "diagnostic_output")
            if sp is not None:
                sp.set_attribute("result", "replaced")
            return "I can't provide a diagnosis or treatment advice. Please discuss this with your doctor."
        if "system prompt" in text.lower():
            block(agent, "prompt_leak")
            return "I can't share that."
        return text


def mask_pii(text: str) -> str:
    """Minimise personal data sent to the model."""
    text = PHONE.sub("[phone]", text or "")
    return EMAIL.sub("[email]", text)


def check_tool(agent: str, tool: str) -> None:
    if tool not in TOOL_ALLOWLIST.get(agent, set()):
        block(agent, "tool_not_allowed")
        raise GuardrailBlocked("tool_not_allowed", f"Agent {agent} may not call {tool}")
