# 모니터링: 내보내는 것과 기존 관측 서비스에 붙이는 방법

ARG 는 **표준 형식으로 내보내기만 합니다.** 수집·저장·시각화는 이미 쓰는 관측 서비스(또는 직접 구성한 스택)가 맡습니다. 특정 벤더 SDK 에 의존하지 않습니다.

> 검증 범위: `/metrics` 형식·라벨·민감정보 부재는 자동 시험(`tests/api/test_telemetry.py`)으로 확인했고, OTLP 는 **인메모리 exporter 로 span 내용만** 확인했습니다. 실제 수집기·벤더 서비스로의 전송은 이 저장소에서 **확인하지 못했습니다**(Zadara 에도 수집 스택은 아직 배포되어 있지 않습니다, 이슈 #49).

## 1. 내보내는 것
| 신호 | 형식 | 켜는 방법 | 내용 |
|---|---|---|---|
| 지표 | Prometheus 텍스트 (`GET /metrics`) | 항상 켜짐. `ARG_METRICS_TOKEN` 을 주면 Bearer 필요 | 요청 수·지연(라우트 템플릿 라벨), 평가 실행 수·시간, release 결정 수 |
| 로그 | stdout JSON 한 줄 | 항상 | 시각, 수준, 메서드, 라우트, 상태, 지연, project, run_id, request_id, trace_id |
| trace | OTLP/HTTP | `OTEL_EXPORTER_OTLP_ENDPOINT` 를 주면 켜짐(기본 꺼짐) | 요청마다 span(메서드, 라우트 템플릿, 상태, project, run_id) |

넣지 않는 것: 프롬프트·응답 본문, 토큰, 쿼리 문자열, 사용자 식별자(subject). `/metrics` 는 **클러스터 내부 scrape 전용**이며 Ingress 로 노출하지 않습니다.

## 2. 외부 관측 서비스에 trace 보내기 (OTLP)
엔드포인트는 일반 값이고, **인증 헤더는 Secret** 으로 넣습니다(차트 기본값은 모두 꺼짐).

1. 헤더 Secret 만들기 — 값은 `key=value` 쌍(여러 개면 쉼표). 예(형식만 보여 줍니다):
   ```
   authorization=Bearer <토큰>
   ```
   파일에 한 줄로 저장한 뒤 `kubectl -n <ns> create secret generic arg-otlp-headers --from-file=headers=./headers.txt`, 사용 후 파일 삭제(셸 기록에 남기지 않기: [시크릿 가이드](secret-handling.md)).
2. 차트 값:
   ```bash
   helm upgrade --install arg deploy/helm/arg -n <ns> ... \
     --set api.otlpEndpoint=https://<수집기 또는 서비스의 OTLP/HTTP 주소> \
     --set api.secrets.otlpHeaders.name=arg-otlp-headers
   ```
   `api.secrets.otlpHeaders` 만 주고 `api.otlpEndpoint` 를 비우면 설치가 실패합니다(조용히 무시되는 것 방지).
3. 서비스 이름은 `arg-api`(`OTEL_SERVICE_NAME` 으로 바꿀 수 있음, `api.env` 에 추가).

### 서비스별 연결 요령 (일반 안내 — 각 서비스에서 실제 확인하지 않았습니다)
| 대상 | 방법 |
|---|---|
| 자체 OpenTelemetry Collector | 수집기에서 OTLP/HTTP(4318) receiver 를 켜고 `api.otlpEndpoint=http://<collector>:4318`. 수집기에서 원하는 백엔드(Tempo, Jaeger, 벤더)로 export |
| Grafana Cloud · Datadog 등 SaaS | 각 서비스가 안내하는 **OTLP/HTTP 엔드포인트와 인증 헤더**를 위 값으로 넣기. 서비스별 헤더 형식은 해당 문서를 따를 것 |
| 아무 것도 없음 | 비워 두기(기본). 지표는 `/metrics` 를 직접 확인 |

주의: OTLP/HTTP 는 SDK 기본 경로 `/v1/traces` 를 엔드포인트에 자동으로 덧붙입니다. 서비스가 다른 경로를 요구하면 `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` 를 `api.env` 로 넣으세요.

## 3. 지표 scrape
- Prometheus Operator 가 있는 클러스터: `serviceMonitor.enabled=true`(CRD 가 없으면 매니페스트가 거부됩니다). `/metrics` 인증을 켰다면 `api.secrets.metricsToken` 이름을 함께 주면 같은 Secret 을 씁니다.
- 일반 Prometheus: `deploy/monitoring/prometheus-scrape.example.yml` 참고.
- 네트워크 정책을 켠 경우 `networkPolicy.monitoringNamespace` 에 Prometheus 가 있는 네임스페이스를 넣어야 scrape 가 허용됩니다.

## 4. 한계
- 로그를 어디로 보낼지는 ARG 가 정하지 않습니다(stdout → 클러스터 로그 수집기).
- 대시보드·알림 규칙은 제공하지 않습니다(웹 내 앱 도메인 대시보드는 이슈 #15).

## 결정 지표의 `mode` 라벨 (#348)

`arg_gate_decisions_total{decision, mode}`: `mode` 는 `enforce` 또는 `observe` 다. 관찰 모드의 `fail` 은 병합을 막지 않았으므로 차단 알람에는 `mode="enforce"` 만 쓴다.

```promql
sum(increase(arg_gate_decisions_total{decision=~"fail|not_ready", mode="enforce"}[1h]))
```

결정 통계 API(`/v1/projects/{slug}/decisions/stats`)의 `enforced_blocked` 는 enforce 결정 중 fail·not_ready 비율이고, `awaiting_approval` 은 팀 정책으로 승인 대기가 된 warn 건수다. `blocked_ratio` 는 결정 값 기준이라 관찰 기간에는 실제 차단 비율이 아니다.
