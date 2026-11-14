# 판정 모델 구성 (메인 + 고위험 교차)

ARG의 Evidence(근거 인용) 점수는 LLM 판정 모델이 매긴다. 기본 구성은 다음과 같다.

| 역할 | 기본값 | 하는 일 |
|---|---|---|
| 메인 판정 | `solar-pro4` (Upstage) | 모든 케이스의 근거 인용을 채점 |
| 교차 판정 | `gpt-6-luna` (OpenAI) | 고위험 라벨(`permission_denied`, `missing_secret_or_config`) 케이스만 같은 기준으로 한 번 더 채점 |

메인과 교차의 성공/실패가 갈리면 그 케이스는 사람 검토로 보낸다(`judge disagreement (main vs cross)`).

## 옵션

```bash
arg run ... --judge solar-pro4 --cross-judge gpt-6-luna --cross-labels permission_denied,missing_secret_or_config
arg run ... --cross-judge none      # 교차 판정 끄기
arg judges --main solar-pro4 --cross gpt-6-luna   # 구성·검증 요약·경고 미리보기(호출 없음)
```

## 막지 않고 경고만 한다

오픈소스라 사용자가 쓰는 제공사를 알 수 없다. 같은 모델·같은 제공사를 고르거나, 우리가 측정하지 않은 모델을 골라도 실행은 막지 않고 경고만 낸다.

교차 판정 모델의 키가 없거나 호출이 실패하면 전체 실행을 실패시키지 않고 교차 판정만 건너뛴다. 결과 JSON의 `evaluator.cross_status`가 `ok` / `skipped_no_targets` / `unavailable` 중 하나로 남는다.

## 우리가 이 정도 검증했다 (참고용)

| 모델 | 어려운 경계 33건 정확도 | 형식 성공 | 반복 일치 | 1,000회당 비용 |
|---|---|---|---|---|
| solar-pro4 | 78.8% | 100% | 약 97% | 약 $0.51 |
| gpt-6-luna | 75.8% | 100% | 약 94% | 약 $0.60 |
| claude-haiku-5-5 | 78.8% | 약 87% | 약 95% | 약 $0.46 |
| solar-mini4 | 66.7% | 100% | 약 96% | 약 $0.15 |
| gpt-5.4-nano | 63.6% | 99.9% | 약 91% | 약 $0.69 |
| gpt-5-nano | 21.2% | 98.8% | 약 84% | 약 $0.18 |

한계: 원인 분류 정확도이며 판정(근거 인용 YES/NO) 자체를 검증한 것이 아니다. 정답 세트가 작아(어려운 경계 33건, 고위험 64건) 참고용이다. 공개 OSS CI 로그 3천여 건, 2026-11 자체 검증. 표에 없는 모델은 "검증 이력 없음"으로 표시한다. "검증됨" 등급·배지는 두지 않는다.
