# 판정 모델 구성 (메인 + 고위험 교차)

ARG의 Evidence(근거 인용) 점수는 LLM 판정 모델이 매긴다. 기본 구성은 다음과 같다.

| 역할 | 기본값 | 하는 일 |
|---|---|---|
| 메인 판정 | `solar-pro4` (Upstage) | 모든 케이스의 근거 인용을 채점 |
| 교차 판정 | `solar-mini4` (Upstage) | 고위험 라벨(`permission_denied`, `missing_secret_or_config`) 케이스만 같은 기준으로 한 번 더 채점 |

메인과 교차의 성공/실패가 갈리면 그 케이스는 사람 검토로 보낸다(`judge disagreement (main vs cross)`).

## 기본 구성이 같은 제공사라는 점 (쉬운 말로)

기본 구성의 메인(`solar-pro4`)과 교차(`solar-mini4`)는 둘 다 Upstage 모델이다. 같은 회사 모델끼리는 비슷한 방식으로 틀릴 수 있어서, **제공사가 다른 모델로 교차 판정하는 것보다 독립성이 약하다.** 기본값을 이렇게 둔 이유는 비용(`solar-mini4`는 호출 1,000회당 약 $0.15)과, 다른 제공사 크레딧(OpenAI)이 소진돼 있었기 때문이다.

- 실행할 때 이 사실을 **한 번만 안내**하고(`[판정 모델 안내]`), 결과 JSON에는 `evaluator.judge_cross_same_provider: true`로 남긴다. 경고가 아니라 "알고 쓰는 기본 구성"이라는 표시다.
- 독립성을 높이려면 제공사가 다른 모델을 고른다. 예: `--cross-judge gpt-6-luna`(OpenAI), `--cross-judge claude-haiku-5-5`(Anthropic, 형식 성공이 약 87%라 주의). 이 경우 안내·경고가 나오지 않는다.
- 기본 구성이 **아닌** 같은 제공사 조합을 직접 고르면 예전처럼 경고가 나온다.
- `solar-mini4`는 분류 정확도(어려운 경계 33건 66.7%)만 측정했고, **교차 판정 역할로는 아직 검증하지 않았다.** TODO: `reports/12_solar-mini4_후보_검증.md`(진행 중) 결과가 나오면 이 문서와 `arg/judges.py`의 `CROSS_ROLE_UNVALIDATED`를 갱신한다.

## 옵션

```bash
arg run ... --judge solar-pro4 --cross-judge solar-mini4 --cross-labels permission_denied,missing_secret_or_config
arg run ... --cross-judge none      # 교차 판정 끄기
arg judges --main solar-pro4 --cross solar-mini4   # 구성·검증 요약·경고 미리보기(호출 없음)
```

## 막지 않고 경고만 한다

오픈소스라 사용자가 쓰는 제공사를 알 수 없다. 같은 모델·(기본 구성이 아닌) 같은 제공사를 고르거나, 우리가 측정하지 않은 모델을 골라도 실행은 막지 않고 경고만 낸다.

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
