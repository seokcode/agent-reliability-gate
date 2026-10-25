# License and third-party notes (checklist, not legal advice)

- This repository has **no LICENSE file on purpose**: the license decision (Apache-2.0 is the current recommendation) awaits ownership and license review. Do not add one without that decision.
- Python dependencies are pinned in `requirements.lock` (97 packages) and `pyproject.toml`. A license scan and an SBOM were **not** produced yet. To do before publishing: generate an SBOM (for example CycloneDX), scan licenses, add a NOTICE file if required.
- Frontend dependencies are pinned in `frontend/package-lock.json`; the same scan/SBOM to-do applies.
- Container base images (`python:3.12-slim`, `postgres:18`, `node:24-slim`, `nginxinc/nginx-unprivileged`) carry their own licenses.
- Synthetic evaluation cases under `data/ci/` are team-made. External datasets (for example LogChunks, CC BY 4.0) must stay out of git (`data/external/` is ignored) and need attribution when used.
- LiteLLM, Langfuse and DeepEval are used only as separately installed upstream components through adapters.
