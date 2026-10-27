"""관측 프록시(#96, #49): ARG 웹이 Prometheus 를 직접 보지 않고 이 레이어를 통해서만 질의한다.

원칙(opus 설계 리뷰):
- **임의 PromQL 금지.** 사용자는 패널 이름만 고르고, PromQL·step·range 상한은 서버가 정한다(비싼 쿼리로 Prometheus 를 마비시키는 입력을 막는다 — 신뢰 경계).
- Prometheus 는 ClusterIP 전용이라 브라우저가 직접 붙지 못한다. 이 프록시가 세션/토큰 인증을 재사용한다.
- 비밀값·원문 쿼리는 로그에 남기지 않는다.

PANELS 는 고정 패널 레지스트리다. 각 패널은 하나 이상의 PromQL 시리즈를 range query 로 돌려준다.
"""
from __future__ import annotations

from dataclasses import dataclass

# /metrics·/healthz 같은 운영 경로는 그래프에서 제외한다(scrape 자체가 요청률을 차지하지 않도록).
_EXCLUDE_ROUTES = '{route!~"/metrics|/healthz|/readyz"}'

# 기간 선택 → (range 초, step 초). 서버가 상한을 정한다(과도한 포인트 수 방지).
RANGES: dict[str, tuple[int, int]] = {
    "15m": (15 * 60, 15),
    "1h": (60 * 60, 30),
    "6h": (6 * 60 * 60, 120),
    "24h": (24 * 60 * 60, 300),
}
DEFAULT_RANGE = "1h"


@dataclass(frozen=True)
class Series:
    key: str            # 범례 키(라벨 기반)
    promql: str


@dataclass(frozen=True)
class Panel:
    id: str
    title: str
    unit: str           # "rps" | "s" | "ratio" | "count"
    series: tuple[Series, ...]


# rate window 는 step 보다 충분히 크게(5m) 두어 단일노드 저빈도에서도 선이 끊기지 않게 한다.
PANELS: tuple[Panel, ...] = (
    Panel(
        id="request_rate", title="요청률(경로별)", unit="rps",
        series=(Series("by_route", f"sum by (route) (rate(arg_api_requests_total{_EXCLUDE_ROUTES}[5m]))"),),
    ),
    Panel(
        id="latency_p95", title="p95 지연(경로별)", unit="s",
        series=(Series("p95", "histogram_quantile(0.95, sum by (le, route) (rate(arg_api_request_seconds_bucket[5m])))"),),
    ),
    Panel(
        id="error_ratio", title="5xx 에러 비율", unit="ratio",
        series=(Series("5xx", 'sum(rate(arg_api_requests_total{status=~"5.."}[5m])) / clamp_min(sum(rate(arg_api_requests_total[5m])), 0.0001)'),),
    ),
    Panel(
        id="gate_decisions", title="release 결정(1h 증가, 결정별)", unit="count",
        series=(Series("by_decision", "sum by (decision) (increase(arg_gate_decisions_total[1h]))"),),
    ),
    Panel(
        id="eval_runs", title="평가 실행(1h 증가, 상태별)", unit="count",
        series=(Series("by_status", "sum by (status) (increase(arg_eval_runs_total[1h]))"),),
    ),
)

_PANELS_BY_ID = {p.id: p for p in PANELS}


def panel(panel_id: str) -> Panel | None:
    return _PANELS_BY_ID.get(panel_id)


def panels_catalog() -> list[dict]:
    return [{"id": p.id, "title": p.title, "unit": p.unit} for p in PANELS]
