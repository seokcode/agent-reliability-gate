# License and third-party notes (not legal advice)

- **License: Apache-2.0** (decided by the repository owner on 2026-12-24; [`LICENSE`](../LICENSE), [`NOTICE`](../NOTICE)).
- Dependency check before the decision: the inventory in [license-inventory.md](license-inventory.md) (`python scripts/license_inventory.py`, 2026-12-24) found 0 strong-copyleft or non-commercial entries and 0 unknown ones among 99 Python pins and 521 npm entries.
- `psycopg` (LGPL-3.0) and the MPL-2.0 packages are used unmodified as separately installed dependencies. In the container images their license files stay next to the packages.
- Data: synthetic cases under `data/ci/` are team-made. `data/ci/real/` holds LogChunks excerpts, and `scenarios/s30`–`s32` quote lines from them, under **CC BY 4.0**, not Apache-2.0 (`data/ci/real/SOURCES.md`, `NOTICE`). `data/logsage/` holds only our labels and notes; the LogSage log text has no stated license and stays out of git (`data/external/` is ignored).
- Container base images (`python:3.12-slim`, `postgres:17`, `node:24-slim`, `nginxinc/nginx-unprivileged`) and separately installed components (LiteLLM, Langfuse, the monitoring stack) carry their own licenses.
