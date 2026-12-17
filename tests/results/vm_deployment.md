# Single-server deployment (Azure VM) - results

- VM: Ubuntu 24.04, `MS3-gk`, resource group Beulix. Docker + docker compose v2.
- Stack: 13 app containers (one image), Postgres 16, OpenTelemetry collector, Prometheus, Grafana.
- Deploy: `git clone` -> copy `.env` (scp, not in Git) -> `docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d`.
- Public endpoints: website `http://<vm-ip>:8000`, Grafana `http://<vm-ip>:3000` (Prometheus bound to localhost only).
- 2026-12-17: `python tests/e2e_scenarios.py http://<vm-ip>:8000` -> **All 23 checks passed** (run from a separate machine).
- CD: GitHub Actions job `deploy-vm` (after `test`) pulls `main`, rebuilds the image and restarts the stack over SSH, then smoke-tests from outside.
