# Security

ARG is pre-release (v0.1, Preview). Please do not use it for production decisions yet.

## Reporting a vulnerability
Open a private security advisory on this GitHub repository (Security tab). Do not post exploit details in public issues. A response SLA has not been defined yet.

## Design rules the code enforces (with the test that covers each)
- The browser calls ARG API only; upstream keys (LiteLLM, Langfuse, model providers) and the DB URL are never sent to the browser (`arg/api/auth.py` does not read upstream keys).
- API tokens are stored server-side as sha256 hashes; roles are checked per project (`tests/api/test_api.py`).
- Release approvals come from the database (dataset approved by digest, policy thresholds approved), not from fields in a submitted policy file (`tests/api/test_api.py`).
- `not_ready`, non-comparable results, malformed input and missing required metrics cannot be overridden (`tests/test_policy.py`, `tests/api/test_api.py`).
- Stored results omit model response text, judge reasons and error bodies (`tests/api/test_api.py`, `scripts/e2e.py`).
- Evaluation Jobs have no DB access, no service-account token, a read-only root filesystem, dropped capabilities, and verify the dataset digest before evaluating (`tests/test_executors.py`, `tests/test_job_entry.py`).
- Telemetry carries route templates and enums only: no prompts, responses, tokens, query strings or user identifiers (`tests/api/test_telemetry.py`).
- Third-party services are reached only through adapters (`tests/test_import_boundary.py`).

## Known gaps
- Authentication is a token-hash file (and an opt-in dev token). OIDC is not implemented.
- No rate limiting, and no TLS termination in this repository (TLS belongs to the ingress).
- Container images: the publish workflow (`.github/workflows/publish-images.yml`) now scans each
  published digest with Trivy (fails on fixable HIGH/CRITICAL), signs it with cosign keyless, and
  attaches a syft SPDX SBOM attestation. App base images are `python:3.12-slim` and
  `nginxinc/nginx-unprivileged:alpine`. **UNVERIFIED**: the workflow has not been run on GitHub yet,
  so no signed/attested digest exists and the scan gate's real output is unconfirmed. Base images are
  still pinned by tag, not digest.
- PostgreSQL backup image (`backup.image`, `postgres:17`) previously showed 3 fixable HIGH CVEs with
  no fixed packages in Debian Trixie. Re-check before public release: run
  `trivy image --severity HIGH,CRITICAL --ignore-unfixed postgres:17`; if still unfixed, either pin a
  digest with a documented justification or switch to an image with fixes. Tracked in issue #5.
- Downloaded datasets are treated as untrusted input, but no sandbox beyond the evaluation Job settings exists.
