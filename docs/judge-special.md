# 백준식 판정 보강 (#209)

백준·코드포스의 채점 방식에서 ARG 에 없던 네 가지를 더했다. 입력 생성기와 오라클은 이미 `arg gen`([generated-eval.md](generated-eval.md))에 있다.

| 백준의 개념 | ARG | 명령·필드 |
|---|---|---|
| 스페셜 저지(정답이 여럿) | 정답 허용 목록 | 케이스 행의 `accept` |
| 공개 예제 / 비공개 테스트 | 공개/비공개 분리 | `arg split` |
| 재채점(rejudge) | 저장된 응답을 새 정답으로 다시 채점 | `arg rescore` |
| 판정 결과(AC/WA/PE/…) | 판정 분류 | 결과 요약 `usage.verdicts` |

## 1. 정답이 여럿인 케이스: `accept`

경계가 모호해 정답을 하나로 못 박기 어려운 케이스(예: 레지스트리 인증 실패가 `image_pull_error` 인지 `missing_secret_or_config` 인지)는 케이스 행에 `accept` 를 둔다.

```json
{"id": "c1", "category": "missing_secret_or_config", "expected_root_cause": "missing_secret_or_config",
 "accept": ["image_pull_error"], "evidence": "..."}
```

- `correctness` 는 응답 라벨이 `expected_root_cause` **또는** `accept` 중 하나면 정답이다.
- `accept` 의 라벨은 `labels.json` 에 있어야 한다(없으면 실행 전에 거부).
- **데이터셋 지문**: `accept` 는 정답의 정의이므로 지문에 반영되지만, **`accept` 가 있는 케이스에서만** 반영한다. 기존 데이터셋의 지문은 바뀌지 않는다.
- 한계: `accept` 를 남발하면 평가가 쉬워진다. 정말 사람이 둘 중 하나로 정하지 못한 케이스에만 쓰고, 그 비율을 보고서에 적는다.

## 2. 공개/비공개 분리: `arg split`

```bash
arg split --cases cases.jsonl --out-dir out/split --hidden-frac 0.3 --seed 0
# out/split/cases.public.jsonl, cases.hidden.jsonl, cases.split.json, labels.json
```

- 배정은 `sha256(seed|id)` 기준이다. 같은 입력은 항상 같은 결과이고, **케이스를 더해도 기존 케이스의 배정은 바뀌지 않는다**.
- **규칙: 프롬프트·설정 조정은 공개 파일로만 한다. 비공개 파일은 최종 확인과 게이트에만 쓴다.** 비공개로 조정하기 시작하면 다시 학습한 데이터가 된다.
- 이유: 2026-11-13 실데이터 검증에서 프롬프트를 고친 데이터에서는 +13p, 학습에 쓰지 않은 데이터에서는 -2p 였다.
- 라벨별 비율을 맞추지는 않는다(맞추면 케이스를 더할 때 배정이 바뀐다). 비공개에 라벨이 하나도 없으면 경고한다.

## 3. 재채점: `arg rescore`

```bash
arg rescore --raw out/head.raw.json --cases cases_v2.jsonl --out out/head.rescored.raw.json
arg convert --raw out/head.rescored.raw.json --out out/head.json
```

- 저장된 응답을 새 정답(`expected_root_cause`·`accept`·`labels.json`)으로 **모델 호출 없이** 다시 채점한다. 정답을 고치거나 라벨 규약이 바뀔 때, 모델을 다시 부르지 않아 비용이 들지 않고 모델의 비결정성도 섞이지 않는다.
- 하는 일: 응답을 새 라벨 집합으로 다시 파싱하고 `correctness` 를 다시 계산한다. 새 지문과 `rescored_from`(이전 지문) 을 `config` 에 남긴다.
- 새 파일에 없는 케이스의 호출은 버리고, 새 파일에만 있는 케이스는 "평가되지 않음"으로 보고한다.
- **Evidence(LLM 판정) 점수는 다시 계산하지 않는다.** 응답이 같으므로 대개 그대로 쓸 수 있지만, 케이스의 `evidence`(입력 로그)가 바뀌었다면 그 점수는 낡았으므로 경고를 낸다.

## 4. 판정 분류: `usage.verdicts`

호출 하나하나를 넷 중 하나로 분류하고 합계를 낸다(합계 = `n_calls`).

| 판정 | 뜻 |
|---|---|
| `correct` | 정답 |
| `wrong` | 형식은 맞고 라벨이 오답 — **모델이 틀린 것** |
| `format_error` | 응답을 라벨로 읽지 못함(파싱 실패) |
| `output_truncated` | 출력 상한에 잘림 — 측정 설정의 문제 |

우선순위는 `output_truncated` > `format_error` > `correct`/`wrong` 이다. 출력이 잘리면 답이 비어 형식 오류처럼 보이므로 원인인 잘림을 먼저 가른다. 이유: 2026-11-13 측정에서 Haiku 응답의 약 11%가 출력 상한(500토큰)에서 잘렸는데 오답으로 세고 있었다. `arg run` 이 `판정: correct N | wrong N | ...` 한 줄을 출력한다. 형식 필드(`label_mode`)가 없던 예전 원본은 `correct`/`wrong` 만 나눈다.
