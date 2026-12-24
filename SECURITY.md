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
- Authentication is password login with a session cookie for people, and API keys or a token-hash file for machines. OIDC is not implemented.
- Only failed logins are rate limited (`arg/api/ratelimit.py`, in process, single replica). There is no general request rate limiting, and no TLS termination in this repository (TLS belongs to the ingress).
- Container images: the publish workflow (`.github/workflows/publish-images.yml`) scans each published digest with Trivy
  (fails on fixable HIGH/CRITICAL), signs it with cosign keyless, and attaches a syft SPDX SBOM attestation. Verified on published
  digests (`docs/image-supply-chain.md`). Base images are pinned by tag, not digest.
- The chart's bundled PostgreSQL has a well-known default password. Set `localPostgres.password` for anything other than a laptop
  (`docs/cloud/quickstart.md` does).
- PostgreSQL backup image (`backup.image`, `postgres:17`): Trivy re-check (trivy 0.76, `--severity HIGH,CRITICAL
  --ignore-unfixed`) on 2026-10 found 26 fixable HIGH/CRITICAL, **all in `/usr/local/bin/gosu`'s Go `stdlib`**
  (1 CRITICAL CVE-2025-68121 + 25 HIGH; net/http, crypto/tls, mime, encoding/xml, etc.). PostgreSQL server
  binaries themselves show no stdlib CVEs. gosu is a tiny setuid-drop helper used only by the entrypoint to step
  down root→postgres; it is not a network server, so the HTTP/TLS/MIME CVEs are not reachable in this use.
  Risk is low (transitive, unreachable), not "no fix available". Remediation options: (a) pin a postgres image
  whose gosu is rebuilt with current Go, (b) drop gosu in favour of the image's `--user`/`su-exec` path, or
  (c) accept with this documented justification. The publish workflow's Trivy gate (`--ignore-unfixed`,
  HIGH/CRITICAL) covers the app images; the postgres backup image is third-party and tracked here. Issue #5.
- Downloaded datasets are treated as untrusted input, but no sandbox beyond the evaluation Job settings exists.

## 공유 시크릿 취급·로테이션

운영에 쓰는 공유 시크릿(클라우드 키, OAuth, dev 토큰, SSH 키 등)의 보관 위치·열람 경계·노출 시 로테이션 절차는 [docs/secret-handling.md](docs/secret-handling.md)를 따른다. 모든 시크릿은 git-ignored이며 값은 Git·문서·채팅·shell history·CLI 인자에 넣지 않는다(#32).
