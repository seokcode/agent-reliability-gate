# 실데이터 게이트 세트의 반복 변동 (A/A, 2026-11-19)

대상: `data/ci/real/gate/cases.jsonl` — LogChunks(CC BY 4.0) 실제 CI 실패 로그 50건(CI 프롬프트의 라벨 공간에 맞춤, **잠정 라벨**, `data/ci/real/SOURCES.md`). 설정은 PR 게이트(`.github/workflows/arg-pr-eval.yml`)와 같다: 에이전트 `solar-mini4`, 프롬프트 `ci_full`, 판정 `solar-pro4`, 교차 판정 `solar-mini4`, 반복 3. 같은 코드·같은 설정으로 3번 실행했다(Upstage 직접 호출, 이 PC). 실행은 각각 1번씩이라 표본이 3개뿐이다.

| 실행 | correctness | correctness_macro | evidence(판정) | 정답/오답/형식오류 |
|---|---|---|---|---|
| 1 | 80.67% | 0.458 | 0.595 | 121 / 29 / 0 |
| 2 | 79.33% | 0.479 | 0.575 | 119 / 30 / 1 |
| 3 | 81.33% | 0.486 | 0.581 | 122 / 28 / 0 |

- **실행 사이 correctness 범위 2.0%p**(sd 0.83%p), 쌍별 차이 0.67 / 1.33 / 2.00%p.
- **같은 케이스의 라벨이 3번 실행에서 달라진 호출 14/150(9.3%).** 정확도가 안정적이어도 개별 케이스는 흔들린다.
- **`correctness_macro` 는 0.458~0.486(범위 2.8%p)로 더 흔들린다.** 이 세트에서 macro 는 라벨 4종의 평균인데 그중 `missing_secret_or_config` 가 1건, `network_timeout` 이 3건이라 한 건이 바뀔 때 크게 움직인다. macro 규칙(허용 하락 5%p)은 이 세트에서는 신뢰하기 어렵다.
- 비용: 실행 1회(150 에이전트 호출 + 판정)가 약 $0.0075(단가표 추정). PR 하나에 base·head 두 번이면 약 $0.015.

## 읽는 법과 한계
- 허용 하락 3%p 와 실행 간 범위 2.0%p 가 가깝다. 두 실행 차이의 표준편차를 sd×√2≈1.2%p 로 어림하면 3%p 는 약 2.6배라, 변동만으로 fail 이 날 확률은 낮지만 0 이 아니다. **표본이 3개라 이 어림은 매우 불확실하다.** 더 정확히 하려면 A/A 를 늘려야 한다(`docs/policy-calibration.md` 7절).
- 50건에서 한 케이스는 정답률 2.0%p(반복 3회로 합치면 150호출 기준 0.67%p)다. 이 데이터에서는 3%p 가 케이스 하나 반 정도의 차이다.
- **라벨 분포가 치우쳤다:** test_failure 34, compile_error 12, network_timeout 3, missing_secret_or_config 1. 나머지 4개 라벨(dependency_conflict, image_pull_error, oom_killed, permission_denied)은 실제 로그가 없어 이 세트로 감지할 수 없다.
- 정답이 사람 확정이 아닌 잠정 라벨이라, 수치는 "이 프롬프트·모델이 잠정 라벨과 얼마나 같은가"다.
- 이 세트는 아직 CI 워크플로에 연결하지 않았다.

재현: `arg run --model solar-mini4 --prompt ci_full --cases data/ci/real/gate/cases.jsonl --judge solar-pro4 --cross-judge solar-mini4 --repeats 3 --no-trace` 를 3번.
