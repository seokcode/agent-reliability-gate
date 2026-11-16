"""Configured model price table (#45). Pure: reads arg/prices.yaml (or ARG_PRICES_FILE) and computes estimates.
No network and no gateway code, so the API layer may use it (tests/test_import_boundary.py)."""
from __future__ import annotations

import os
import pathlib

_PRICES_FILE = pathlib.Path(__file__).with_name("prices.yaml")
_configured: dict | None = None


def configured_prices() -> dict:
    """설정된 단가표(#45, arg/prices.yaml 또는 ARG_PRICES_FILE). 게이트웨이가 비용 헤더를 주지 않을 때 추정에만 쓴다."""
    global _configured
    if _configured is None:
        import yaml
        path = pathlib.Path(os.environ.get("ARG_PRICES_FILE") or _PRICES_FILE)
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except FileNotFoundError:
            data = {}
        models = {}
        for name, p in (data.get("models") or {}).items():
            try:
                i, o = float(p["input_per_1m"]), float(p["output_per_1m"])
            except (KeyError, TypeError, ValueError):
                continue                      # 형식이 틀린 항목은 '모름'으로 둔다(0원으로 보지 않는다)
            if i >= 0 and o >= 0:
                models[name] = {"input_per_1m": i, "output_per_1m": o}
        _configured = models
    return _configured


def estimate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float | None:
    """설정 단가로 계산한 추정 비용(USD). 단가가 없으면 None(모름)."""
    p = configured_prices().get(model)
    if p is None:
        return None
    return (prompt_tokens * p["input_per_1m"] + completion_tokens * p["output_per_1m"]) / 1_000_000
