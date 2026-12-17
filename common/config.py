"""Configuration loader. Every value comes from the environment (Key Vault references in Azure)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SERVICE_PORTS = {
    "gateway": 8000, "identity": 8001, "patient": 8002, "doctor_staff": 8003,
    "appointment": 8004, "emr": 8005, "lab": 8006, "pharmacy": 8007,
    "billing": 8008, "bed_ward": 8009, "notification": 8010, "agents": 8011, "broker": 8012,
}


def env(key: str, default=None):
    v = os.environ.get(key)
    return v if v not in (None, "") else default


def service_url(name: str) -> str:
    return env(f"SVC_{name.upper()}_URL", f"http://127.0.0.1:{SERVICE_PORTS[name]}")


DATA_DIR = Path(env("DATA_DIR", str(ROOT / "data" / "runtime")))
DATA_DIR.mkdir(parents=True, exist_ok=True)

JWT_SECRET = env("JWT_SECRET", "dev-only-secret-change-me-in-key-vault-0123456789")
JWT_ISSUER = env("JWT_ISSUER", "smarthospital-identity")
JWT_AUDIENCE = env("JWT_AUDIENCE", "smarthospital")
TOKEN_TTL_SEC = int(env("TOKEN_TTL_SEC", "3600"))
PATIENT_REF_HMAC_KEY = env("PATIENT_REF_HMAC_KEY", "dev-hmac-key")
BROKER_URL = env("BROKER_URL", service_url("broker"))
SERVICEBUS_CONNECTION_STRING = env("SERVICEBUS_CONNECTION_STRING")
SERVICEBUS_TOPIC = env("SERVICEBUS_TOPIC", "hospital-events")
CRITICAL_ACK_TARGET_SEC = int(env("CRITICAL_ACK_TARGET_SEC", "300"))
