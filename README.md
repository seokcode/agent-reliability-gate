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

This repository intentionally contains only this README and the product implementation plan. It has no ARG application code, database migrations, container images, charts, or installers. Local and Zadara profiles remain **Planned** until the same core end-to-end suite passes on each target. Full offline evaluation requires a local model endpoint and separately validated images and dependencies.

ARG is intended to use an open-source license that permits commercial use. Apache-2.0 is the current recommendation, pending ownership and license review; no license has been selected yet. Third-party components have separate license terms.

## Plan

See [ARG product implementation plan](arg-product-impl-plan-1025.md).
