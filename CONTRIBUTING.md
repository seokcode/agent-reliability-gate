# Contributing

No license has been selected yet (ownership and license review are pending), so please discuss before sending large changes.

## Setup
```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.lock
.venv/Scripts/python -m pip install --no-deps -e .
PYTHONUTF8=1 .venv/Scripts/python -m pytest -q
cd frontend && npm ci && npm test && npm run build
```
PostgreSQL tests are skipped and reported as UNVERIFIED unless `ARG_TEST_DATABASE_URL` is set; `ARG_REQUIRE_DB_TESTS=1` turns the skip into a failure.

## Rules
- Keep LiteLLM, Langfuse and DeepEval behind adapters; `tests/test_import_boundary.py` enforces where they may be imported.
- Never put keys, tokens, DB dumps, kubeconfig or customer data in the repository, docs, logs or telemetry.
- Record each meaningful change and the reason in `docs/dev-log.md`; say what was **not** verified.
- Claude-assisted commits carry a `Co-Authored-By` trailer. Labels and scores produced by a model are provisional until a human confirms them.
