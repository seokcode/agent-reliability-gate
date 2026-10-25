# ARG — Agent Reliability Gate

ARG is planned as one product with four areas: **ARG Web**, **ARG API**, **ARG DB**, and **Monitoring**.

- **ARG Web** is our own frontend. The browser calls ARG API only.
- **ARG API** owns authentication, orchestration, comparisons, and release decisions. It uses only the required LiteLLM and Langfuse APIs/SDKs. DeepEval runs as a required CI release gate and an on-demand evaluation job, not as an always-on service.
- **ARG DB** is ARG-owned PostgreSQL by default. Other upstream databases are needed only when their optional self-hosted services are enabled.
- **Monitoring** exports standard telemetry. Grafana is an optional operator view, with an optional Grafana, Alloy, Prometheus, Loki, and Tempo profile; customers can connect their own monitoring stack.

## Deployment targets

- **Local**: Docker Compose with ARG Web, ARG API, PostgreSQL, and evaluation execution.
- **Zadara**: first cloud target. The current one-node K3s profile is for development and validation, not HA production.
- **AWS/GCP**: future deployment adapters; not yet supported.

## Current status

Implemented on branch `feat/product-impl` (P1–P8 of the plan) and verified on one Windows PC with Docker. Support states follow the plan: **Planned** (no working artifact), **Preview** (works locally, not validated on the target), **Validated** (the core end-to-end suite passed on that target). Nothing is **Validated** yet.

| Area | State | Evidence / limit |
|---|---|---|
| ARG DB (own PostgreSQL 18, Alembic, 9 tables) | Preview | migration up/down round trip and model↔migration diff on a real PostgreSQL 18 container |
| ARG API (RBAC, approvals, runs, comparisons, decisions, override, audit, review queue) | Preview | 101 pytest tests on SQLite and PostgreSQL; `scripts/e2e.py` 20/20 against the containerised stack |
| Policy gate (`arg gate`: pass/warn/fail/not_ready, exit codes) | Preview | `tests/test_policy.py`; thresholds in `policies/default.yaml` are **unapproved defaults** |
| Evaluation execution: local process | Preview | unit tests with a stand-in job |
| Evaluation execution: Kubernetes Job | **Planned** | manifest and API calls are unit-tested only; no cluster was available, so a real Job run is **unverified** |
| ARG Web (React + Vite PWA, API mode) | Preview | 15 vitest tests; checked by hand in a browser against the real API; installability not re-measured |
| Monitoring (`/metrics`, JSON logs, OTLP traces) | Preview | tests check labels and that no secrets or bodies appear; no real OTLP collector was used |
| Containers + local Docker Compose | Preview | images build and run as non-root; the compose stack passes the E2E; images are not scanned or signed |
| Helm values contract | **Planned** | `deploy/helm/` is a values contract only; chart templates belong to the infrastructure repo |
| Zadara (single-node K3s, non-HA) | **Planned** | not deployed from here |
| OIDC login; LiteLLM/Langfuse live use inside the Job | **Planned** | token-hash auth only; adapters are import-boundary tested, not exercised end to end |

See [docs/dev-log.md](docs/dev-log.md) for what changed and why, [docs/runbook.md](docs/runbook.md) to run it, [SECURITY.md](SECURITY.md), and [docs/license-notes.md](docs/license-notes.md). Full offline evaluation still requires a local model endpoint and separately validated images and dependencies.

ARG is intended to use an open-source license that permits commercial use. Apache-2.0 is the current recommendation, pending ownership and license review; no license has been selected yet. Third-party components have separate license terms.

## Plan

See [ARG product implementation plan](arg-product-impl-plan-1025.md).
