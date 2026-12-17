"""Start the whole platform locally (13 processes) without Docker:  python run_local.py
Reads optional settings from .env (AOAI_*, APPLICATIONINSIGHTS_CONNECTION_STRING, ...).
Open http://localhost:8000 when it says ready. Ctrl+C stops everything."""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
APPS = {
    "broker": "services.broker.app:app", "identity": "services.identity.app:app", "patient": "services.patient.app:app",
    "doctor_staff": "services.doctor_staff.app:app", "appointment": "services.appointment.app:app", "emr": "services.emr.app:app",
    "lab": "services.lab.app:app", "pharmacy": "services.pharmacy.app:app", "billing": "services.billing.app:app",
    "bed_ward": "services.bed_ward.app:app", "notification": "services.notification.app:app", "agents": "agents.app:app",
    "gateway": "services.gateway.app:app",
}
sys.path.insert(0, str(ROOT))
from common.config import SERVICE_PORTS  # noqa: E402


def load_env():
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            if line.strip() and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


def main():
    load_env()
    only = sys.argv[1:] or list(APPS)
    logs = ROOT / "data" / "runtime" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    procs = {}
    for name in only:
        out = open(logs / f"{name}.log", "w")
        procs[name] = subprocess.Popen([sys.executable, "-m", "uvicorn", APPS[name], "--port", str(SERVICE_PORTS[name]),
                                        "--host", "127.0.0.1", "--log-level", "warning"], cwd=ROOT, stdout=out, stderr=subprocess.STDOUT,
                                       env={**os.environ, "PYTHONPATH": str(ROOT)})
    print(f"Starting {len(procs)} services (logs in {logs}) ...")
    deadline = time.time() + 60
    pending = set(only)
    while pending and time.time() < deadline:
        for n in list(pending):
            try:
                if httpx.get(f"http://127.0.0.1:{SERVICE_PORTS[n]}/health", timeout=1).status_code == 200:
                    pending.discard(n)
                    print(f"  up  {n:13s} :{SERVICE_PORTS[n]}")
            except Exception:
                if procs[n].poll() is not None:
                    print(f"  FAILED {n} - see {logs / (n + '.log')}")
                    pending.discard(n)
        time.sleep(0.5)
    print("\nSmart Hospital Platform ready ->  http://localhost:8000   (users: patient / doctor / nurse / reception / lab /"
          " pharmacist / billing / admin / sre, password Pass@123)\n")
    try:
        reported = set()
        while True:
            for n, p in procs.items():
                if p.poll() is not None and n not in reported:
                    reported.add(n)
                    print(f"  ! {n} exited with code {p.returncode} (see logs)")
            time.sleep(3)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs.values():
            p.terminate()


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    main()
