# CityCare Smart Hospital Platform (Milestone 3)

This is a hospital platform for the fictional CityCare hospital. It has:
- a public website and role-based portals for 9 personas;
- 11 FastAPI microservices plus a gateway and a message broker;
- event-driven workflows using the outbox pattern and dead-letter queues;
- 7 AI agents coordinated by a LangGraph orchestrator, with RAG, guardrails and human approval;
- full observability on Azure.

> **Synthetic data only.** AI output is decision support for staff and never a diagnosis. Telemetry carries no names, contact details, clinical text or lab values.

## Quick start (local, no Azure needed)

```bash
pip install -r requirements.txt
python run_local.py            # starts 13 processes, then open http://localhost:8000
python tests/e2e_scenarios.py  # 5 scenarios + safety + concurrency tests (23 checks)
pytest -q tests/test_unit.py   # 31 unit tests: lab flags, billing, claim rules, guardrails, RAG
```
Or with containers (brief phase 9): `docker compose up --build -d`, then open http://localhost:8000 and run `python tests/e2e_scenarios.py http://localhost:8000`. Compose runs:
- all 13 services;
- **PostgreSQL** with one database per service;
- the local broker;
- an **OpenTelemetry collector** that receives traces and metrics over OTLP.

`pytest -q tests/test_contracts.py` runs the contract tests (event fields and API routes that consumers depend on). Results are in `tests/results/phase9_local_containers.md`.

Every model call has a deterministic fallback, so the platform runs fully without Azure. Fill in `.env` (copy `.env.example`) to switch on Azure OpenAI, App Insights, Blob, Service Bus or AI Search.

### Demo accounts (password `Pass@123`)
| User | Role | What to try |
|---|---|---|
| `patient` | Patient (P-1001, penicillin allergy) | Book via the wizard or the chat ("I need a skin doctor tomorrow morning"), reports, bills with "Explain", privacy settings |
| `reception` | Receptionist | Today's board, check-in, walk-in, register a patient (duplicate check), book for a patient |
| `nurse` | Nurse | Vitals and AI triage (try "sudden weakness on one side and slurred speech"), bed board: admit, transfer, discharge |
| `doctor` | Doctor (D-01) | Queue, encounter workspace (allergy banner, notes, lab orders, prescribing, AI summary draft), critical alerts, approvals |
| `lab` | Lab technician | Worklist, enter results (K = 7.0 raises a critical alert) |
| `pharmacist` | Pharmacist | Queue with AI safety warnings and KB citations, override with a reason, dispense, stock |
| `billing` | Billing officer | Unbilled charges, then invoice, AI claim pre-check, documents, approval, submit |
| `admin` | Admin | Clinical ops dashboard, AI operations brief, agents and LLM, security and audit, users |
| `sre` | SRE | Platform health and SLOs, API latency, messaging and DLQ, logs explorer, incident drills |

## Architecture

```
Browser (SPA: public site + 9 role portals, AI chat widget)
   |  HTTPS, JWT
API Gateway :8000  - auth, rate limits, body limits, correlation id, static frontend, /api/platform/* fan-out
   |  internal HTTP (circuit breaker + retries, user token propagated)
identity 8001  patient 8002  doctor_staff 8003  appointment 8004  emr 8005  lab 8006
pharmacy 8007  billing 8008  bed_ward 8009  notification 8010  agents 8011
   |  transactional outbox -> topic "hospital-events" (Service Bus / local broker 8012)
   |  one subscription per consumer, SQL filter on event_type, DLQ after 5 deliveries
   '- each service: own database (SQLite or Postgres), audit_log, processed_events, failed_work
```

| Service | Owns | Key rules |
|---|---|---|
| identity | users, roles, JWT | PBKDF2 hashes, least privilege, login rate limit |
| patient | demographics, consent, insurance | duplicate check, patient sees only self, audited reads |
| doctor_staff | departments, doctors, slots | public directory |
| appointment | bookings, waitlist, OPD queue | **one active booking per slot (unique constraint)**: 20 parallel bookings give 1×201 and 19×409; cancellation offers the slot to the waitlist |
| emr | encounters, vitals, notes (amend history), allergies, orders, prescriptions, approved summaries | summaries saved only after a human approves |
| lab | catalog, orders, results, critical alerts | range flags; critical value pages the doctor; ack SLO 5 min; patients see only released results |
| pharmacy | drugs, stock, verification queue | override or reject needs a reason; low-stock event |
| billing | charges from events, invoices (PDF to Blob), payments, claims | totals reconcile; claim pre-check rules; IPD invoice on discharge; saga compensation |
| bed_ward | wards, beds, admissions | conditional bed allocation (no double allocation), transfer, discharge |
| notification | templates, outbox sender, reminders | retries, then failed work and redrive; dedup key, so a replay never sends twice |
| agents | AI agents and orchestrator | see below |

### AI agents (`agents/`)
A LangGraph `StateGraph` runs every request through the same nodes:
- `input_guard` handles prompt injection, diagnosis requests, cross-patient access and red flags.
- `route`, then `agent`, then `output_guard` (no diagnostic language and no PII; numbers must match the source data).
- `approval` (human in the loop) or `escalate`, then `audit`.

A MemorySaver checkpointer keeps per-session state.

| Agent | Autonomy | Does | Human gate |
|---|---|---|---|
| Appointment Concierge | L3 | Books, reschedules and cancels by chat; answers the FAQ from RAG | Explicit "1/2/yes" confirmation before any change |
| Triage | L1 | Rules first (red flags always escalate); the model may only *raise* urgency | Nurse decides |
| Clinical Documentation | L1 | Visit or discharge summary drafts grounded in EMR facts with `[source]` tags | Doctor approves or edits before it is saved |
| Lab Results | L1 | Plain-language explanation; numbers checked against the results | Doctor approves, which releases results to the patient |
| Pharmacy Safety | L2 | Allergy-class, interaction, dose and stock checks with KB citations | Pharmacist verifies or overrides with a reason |
| Billing & Insurance | L2 | Claim pre-check, bill explanation (amounts must match the invoice) | Billing officer approves claim submission |
| Operations | L1 | Parallel fan-out to 5 services; brief with a source for every figure; surge warnings | Admin |

How the agents work:
- **Tools:** agents call the services only through `ToolContext`. It enforces a per-agent allow-list, uses the *user's* token, so service-side RBAC still applies, and traces every call as `tool.call`.
- **MCP:** each agent's allow-listed tools are served as an MCP server (JSON-RPC: `initialize`, `tools/list`, `tools/call`) at `POST /api/agents/mcp/{agent}`. It uses the same allow-list, RBAC and tracing as the agents.
- **A2A:** each agent publishes an A2A card at `/a2a/{agent}/card` and accepts tasks at `/a2a/{agent}/tasks`. Set `A2A_<AGENT>_URL` to run an agent remotely.
- **RAG:** chunks from `data/kb/*.md`. Retrieval is local BM25, or Azure AI Search hybrid (`python -m agents.rag_index` to build the index).
- **Memory:** short-term memory is per session. Long-term memory holds *non-clinical* preferences, and only with consent.
- **Cost control:** daily token budget, max tokens per request, token metrics per agent.

## Azure resources (keep it lean)

| Priority | Resource | Notes / what to send back |
|---|---|---|
| Must | **Resource group** | e.g. `rg-smart-hospital` |
| Must | **Azure AI Foundry** resource and project | Deploy `gpt-4o-mini` named **`chat`** and `text-embedding-3-small` named **`embed`**. Send the endpoint and key, which become `AOAI_ENDPOINT`, `AOAI_API_KEY` |
| Must | **Log Analytics workspace + Application Insights** (workspace-based) | `APPLICATIONINSIGHTS_CONNECTION_STRING` |
| Must | **Storage account** with container `invoices` | `AZURE_STORAGE_CONNECTION_STRING` |
| Deploy | **Container Registry** (Basic), **Container Apps environment**, **Key Vault** | Used by `infra/deploy.sh`; secrets are read from Key Vault |
| Optional | Service Bus (Standard, for topics), AI Search (Free), PostgreSQL Flexible (B1ms) | Without them: local broker, BM25, SQLite (1 replica per service) |
| Skip | API Management, Redis | The gateway service covers these needs |

Steps:
1. Fill `.env`, then run `python run_local.py`. The Agents & LLM page shows the model in use.
2. To deploy, copy `infra/deploy.env.example` to `infra/deploy.env`, put the secrets in Key Vault (names listed in that file), then run `bash infra/deploy.sh`.
3. Alerts: `RG=... APPI=... ONCALL_EMAIL=... bash infra/monitoring/alerts.sh`.
4. Dashboards: import `monitoring/workbook.json` (Workbooks, Advanced editor). It has 6 tabs built from `monitoring/queries/*.kql`.

## Observability
- **Traces:** OpenTelemetry to Azure Monitor. The `traceparent` is carried inside event envelopes, so one trace follows request, then outbox, then bus, then consumer.
- **Correlation id:** set on every request, error, log line and event.
- **Metrics:** RED per route, plus business metrics: bookings, OPD wait, bed occupancy, lab turnaround, critical-ack time, DLQ and outbox backlog, agent runs, tokens, guardrail blocks, approvals.
- **Logs:** structured JSON. Patients appear only as an HMAC `patient_ref`.
- **Dashboards:** the in-app consoles for SRE and Admin work locally, and the Azure workbook covers the same 6 dashboards.
- **SLOs:** availability 99.5%, p95 < 800 ms, critical-lab ack 100% < 5 min, 0 critical DLQ.
- **Alerts:** 11 rules, each linked to `monitoring/runbook.md`; error codes are in `monitoring/error_catalogue.md`.
- **Drills:** 5 fault-injection drills. Drill 5 (malformed event to DLQ) has a button in the SRE console.

## Security and privacy
- JWT on every call.
- Role checks in each service, not just the gateway.
- Patient scope enforcement: T2 confirms a patient gets 403 on another patient's record.
- Audit log of reads and writes, with denied attempts recorded.
- Validation errors never echo input.
- Secrets live in Key Vault and Container Apps secrets.
- `.env` is git-ignored, and CI runs a secret scan.
- Only the gateway has external ingress.

## Repository map
```
common/      shared kit: config, auth, http client (breaker), bus (outbox, Service Bus), telemetry, logging, errors, synthetic data
services/    gateway, identity, patient, doctor_staff, appointment, emr, lab, pharmacy, billing, bed_ward, notification, broker
agents/      orchestrator (LangGraph), specialists, guardrails, rag, rag_index, tools, llm, app (API + A2A)
frontend/    index.html, styles.css, app.js (site, patient, reception), views.js (clinical, ops, SRE)
data/kb/     knowledge base (synthetic policies, protocols, drug and tariff rules)
events/      event catalogue and sagas
infra/       deploy.sh (ACR, Container Apps, Service Bus subscriptions), monitoring/alerts.sh
monitoring/  KQL query pack, workbook.json, runbook, error catalogue
tests/       e2e_scenarios.py (5 scenarios + T1/T2 + safety), test_unit.py
.github/     CI/CD: unit, then secret scan, then e2e, then deploy (OIDC, manual approval)
```

## Design notes (trade-offs)
- **One image, many services.** A `SERVICE` env var picks the app. Builds are fast, versions match everywhere, and each service still deploys and scales separately.
- **SQLite by default, Postgres in Azure.** This keeps local setup at zero. With SQLite, each service runs 1 replica; set Postgres to scale out.
- **Local broker as a stand-in for Service Bus.** It has the same semantics (subscriptions, retries, DLQ, replay), so drills run on a laptop. Set the connection string to switch.
- **Rules before models.** Safety-critical logic is deterministic: red flags, allergies, numbers and claim rules. The model only adds wording and may raise urgency, never lower it. Every agent works with the model off.
- **Human approval is a hard gate.** Clinical text, result release and claim submission only happen in the approval handler, using the *approver's* token.

## Monitoring with Prometheus + Grafana (Docker Hub images)

```
services --OTLP--> otel-collector (:8889 Prometheus exporter) --> Prometheus --> Grafana dashboards + alerts --> Slack
```

Start the app together with the monitoring add-on (set `GRAFANA_ADMIN_PASSWORD`, and optionally `SLACK_WEBHOOK_URL`, in `.env`):

```bash
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d
```

| What | Where |
|---|---|
| Grafana (login `admin` / `GRAFANA_ADMIN_PASSWORD`) | http://<host>:3000 - dashboard **Smart Hospital - Operations** (43 panels: overview, platform health, clinical ops, events & messaging, AI agents & LLM, security) |
| Prometheus (bound to localhost) | http://localhost:9090 |
| Dashboard source | `monitoring/grafana/build_dashboard.py` -> `monitoring/grafana/dashboards/smart-hospital.json` |
| Alert rules + Slack contact point | `monitoring/grafana/provisioning/alerting/alerts.yml` |

Alerts (Grafana-managed, routed to Slack): 5xx rate > 5%, clinical p95 > 800 ms, a service stops reporting (< 13),
dead-letter queue > 0, ward occupancy > 85%, LLM errors, > 10 failed logins in 5 min.
Drill: send 11+ wrong-password logins -> "Burst of failed logins" fires within ~2 minutes.

## Centralised logging with ELK (Docker Hub images)

```
containers (JSON logs on stdout) --> Filebeat --> Elasticsearch --> Kibana
```

```bash
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml -f docker-compose.logging.yml up -d
```

| What | Where |
|---|---|
| Kibana (login `elastic` / `ELASTIC_PASSWORD` from `.env`) | http://<host>:5601 - dashboard **Smart Hospital - Logs overview** |
| Elasticsearch (bound to localhost) | http://localhost:9200 |
| Filebeat config | `monitoring/elk/filebeat.yml` (app JSON fields under `app.*`: service, level, event, error_code, correlation_id, user_role ...) |
| Saved searches + dashboard | `monitoring/elk/build_kibana_objects.py` -> `kibana-objects.ndjson`, imported by the one-shot `elk-setup` container |

Saved searches: all service logs; errors and warnings (what failed, where, why); security (access denied + audit);
messaging failures (dead-lettered, consume/publish failed, notifications); AI agents and LLM; follow one request by
`app.correlation_id` (the id shown in UI error toasts and the `X-Correlation-ID` header).
Logs carry no names, contacts, clinical text or lab values - patients appear only as a hashed `patient_ref`.
