# 작은 정확도 하락은 warn (정책 `small_drop`)

## 왜
2026-11-14 퇴행 주입 테스트(케이스 100건, 변경 14종)에서 정확도가 -2~-4%p 움직이는 구간은 100건으로는 진짜 하락인지 표본 흔들림인지 가를 수 없었다.
또 케이스가 1~4건뿐인 라벨 하나가 바뀌면 라벨 평균(`correctness_macro`)이 크게 움직여 단독으로 fail 이 났다. 그래서 **확실한 하락만 fail, 애매한 하락은 warn(차단하지 않고 사람이 확인)**으로 나눴다.

## 규칙 (`policies/default.yaml` 의 `small_drop`, 구현 `arg/smalldrop.py`)
품질 규칙(`max_drop_pp`, 심각도 fail)이 **흔들림 범위 밖에서** 위반됐을 때만 다시 본다.

| 지표 | 조건 | 결과 |
|---|---|---|
| correctness | 케이스 단위 짝지은 부트스트랩 95% 신뢰구간 상한 < 0 | fail 유지 |
| correctness | 신뢰구간이 0 을 포함 | **warn** |
| correctness | 하락폭이 `always_fail_drop_pp`(기본 10%p) 이상 | 신뢰구간과 무관하게 fail |
| correctness_macro | 케이스가 `min_label_cases`(기본 10)건 이상인 라벨만으로 다시 평균내도 한도 초과 | fail 유지 |
| correctness_macro | 위 라벨만 보면 한도 이내(소표본 라벨이 좌우한 값) | **warn** |

판단하지 않고 기존 규칙(fail)을 그대로 쓰는 경우: `small_drop.enabled: false`/키 없음, 케이스별 자료(`cases_diff`)가 없음, 짝지은 케이스가 `min_cases`(기본 30) 미만,
케이스별 자료에서 다시 구한 변화량이 요약 지표와 1%p 넘게 다름(옛 결과·요약만 있는 입력). 승인 전 정책은 여전히 `not_ready`다.

설정은 모두 정책 파일에서 바꾼다: `enabled, metrics, confidence, resamples, seed, min_cases, min_label_cases, always_fail_drop_pp`. 같은 입력과 `seed` 면 같은 판정이다.

## 데이터 형식
결과 JSON 의 케이스에 선택 필드 `category`(정답 라벨)가 생겼다(어댑터가 채움). 없으면 라벨별 판단은 하지 않는다. 비교 결과 `cases_diff` 에도 `category` 가 실린다.

## 한계
- 기본값(95%, 10건, 10%p, 30건)은 이 정답 세트 100건 한 번의 실험을 보고 정했다. 같은 데이터로 맞춘 값이라 다른 데이터에서는 다를 수 있다. 승인(threshold 보정) 전 기본값이다.
- 신뢰구간은 케이스 독립을 가정한다(같은 저장소 로그가 여럿이면 과소평가). warn 은 "사람이 보라"이지 "안전하다"가 아니다.
- 근거 점수만 떨어지는 퇴행(출력 토큰 상한으로 근거가 잘림)은 이 변경의 범위 밖이다.

## 보정과 승인
이 임계값을 내 데이터로 점검·보정하고 승인하는 방법은 `docs/policy-calibration.md`(`arg policy check/calibrate/approve`)를 보세요. v2 재시험(150건)에서는 `small_drop` 값을 바꿀 근거가 없었고(후보 144개 중 78개가 같은 결과, 5-겹 교차 검증에서 매번 현재 값 선택), 정확도로는 안 잡히는 두 변경을 위해 `evidence`·`format_compliance` 경고 규칙이 제안값으로 추가됐습니다. 모두 승인 전입니다.
