# Phase 9 - containerised local run: results

Date: 2026-12-17 | Host: Docker Engine 29.8.0 (Linux containers)

Command: `docker compose up --build -d` then `python tests/e2e_scenarios.py http://localhost:8000`

| Item | Result |
|---|---|
| Containers | 13 services + postgres:16 + otel-collector, all healthy (Docker health checks) |
| Databases | 12 separate Postgres databases (sh_identity ... sh_agents); no shared database |
| Messaging | Local broker (Service Bus stand-in): outbox, retries, DLQ |
| Telemetry | Services export OTLP traces + metrics to the collector (verified in collector logs) |
| Scenarios 1-5 + safety + T1/T2 | **23 / 23 passed** |
| Unit + contract tests | 103 passed in 2.45s |

Contract tests (`tests/test_contracts.py`) check, from source, that every event field a consumer reads is published by
its producer (17 events, 32 handlers), every subscription has a handler and vice versa, and every cross-service API call
(36) targets a route the provider serves.
