# LogSage 94건 원인 라벨링과 실호출 평가 (#174, 2026-11-16)

#156 에서 근거(Evidence) 케이스로 바꾼 LogSage 실제 GitHub Actions 실패 로그 94건에 원인 라벨을 붙이고, `solar-pro4` 로 한 번 평가했다.

- 출처: LogSage(arXiv 2506.03691, github.com/ByteLuo1029/dataset). **라이선스 표기가 없어 내부 평가용**이다. 로그 원문과 원문이 들어간 모델 출력은 `data/external/`(git 제외)에만 있다.
- 저장소에 넣은 것: 라벨 파일 `data/logsage/labels_provisional.jsonl`(케이스 id, 라벨, 라벨러별 투표, 조정 메모만 있고 로그 줄은 없다. `finalize` 가 로그 조각이 섞이지 않았는지 검사한다), 스크립트 `scripts/logsage_labels.py`, 시험.

## 라벨링 절차

이슈는 **사람 2명의 독립 라벨링**을 요구했다. 이번에는 사람 대신 **모델 2개**가 독립으로 붙였다. 그래서 결과 라벨은 확정 정답이 아니라 `status: provisional` 이다.

1. 두 라벨러가 서로의 답을 보지 않고 같은 라벨 정의(`arg/datasets/labels.py` 14종)와 경계 규칙(`docs/labels.md`, C안·검사 도구는 `other`)으로 라벨을 붙였다.
   - 라벨러 A: Claude(Bedrock).
   - 라벨러 B: Upstage `syn-pro`. 계획은 `solar-pro3` 였지만 Upstage 가 폐기해 호출이 거부됐다(HTTP 400). `solar-pro4` 는 평가 대상이라 라벨러에서 뺐다.
2. 일치도를 쟀다.
3. 갈린 케이스는 Claude 가 두 투표와 로그를 보고 최종 라벨을 골랐다(조정).

## 일치도

| n | 일치 | 일치율 | Cohen κ | 조정한 케이스 |
|---:|---:|---:|---:|---:|
| 94 | 81 | 86.2% | 0.81 | 13 |

- 조정 13건 중 8건이 검사 도구 실패(서식·린트·i18n 검사 등)를 `other` 로 정한 경우다. #202 경계가 실제 로그에서도 가장 많이 갈리는 곳이다.
- 한계: 조정자가 라벨러 A 와 같은 모델(Claude)이라 조정이 A 쪽으로 기울 수 있다.

## 라벨 분포 (provisional)

| 라벨 | 건수 |
|---|---:|
| other | 51 |
| not_found | 10 |
| compile_error | 8 |
| dependency_conflict | 7 |
| missing_secret_or_config | 6 |
| unspecified_failure | 5 |
| permission_denied | 4 |
| network_error | 3 |

`other` 가 절반을 넘는다. LogSage 에 린트·서식·정책 검사 실패가 많아서다. 이 세트의 정답률은 사실상 "검사 도구 실패를 `other` 로 보는가"에 크게 좌우된다.

## 실호출 평가 1회

`arg run --model solar-pro4 --prompt classify-p1 --judge none --repeats 1 --max-tokens 300`. 근거 위치는 사람이 표시한 실패 구간(LogSage `label.json`)에 모델 인용이 들어가는지로 쟀다(`scripts/logsage_labels.py score`).

| 항목 | 값 |
|---|---|
| 정답률 | **83.0%** (78/94) |
| 두 라벨러가 일치한 81건에서 정답률 | 85.2% (69/81) |
| 형식 오류(JSON 답이 깨짐) | 3건 |
| 근거 인용이 있는 출력 | 91/94 |
| 인용이 사람 표시 구간 안에 있음(하나라도) | **79/91 (86.8%)** |
| 인용을 로그에서 찾음 | 83/93 인용 |
| 토큰 | 600,230 (입력 대부분, 로그가 길다) |
| 비용 | 약 $0.092 (추정, `arg/prices.yaml`) |

주요 오답:
- `not_found` → `build_error` 8건. 빌드 후 검사가 산출물(예: `manifest.json`)을 찾지 못한 경우를 모델은 빌드 실패로 봤다. 라벨 경계가 애매한 곳이라 사람이 정해야 한다.
- `other` → `unspecified_failure` 2건, 형식 오류 3건.

근거 위치를 재다가 측정 결함을 하나 고쳤다. `classify-p1` 은 JSON(`{"label", "evidence"}`)으로 답하는데 인용 추출(`arg/evidence.py` `quotes`)은 예전 "라벨 줄 + Evidence 줄" 형식만 읽어 94건 모두 "인용 없음"으로 나왔다. `logsage_labels.locate` 가 JSON 답의 `evidence` 를 읽도록 했다(시험 추가). `arg/evidence.py` 자체는 다른 지표에 영향이 있어 이번에 바꾸지 않았다.

## 라벨링 비용
- `syn-pro` 라벨링: 94호출, 입력 234,924 · 출력 44,566 토큰. `syn-pro` 는 단가표에 없어 금액은 미측정이다.
- Claude(Bedrock) 라벨링·조정: 금액을 따로 재지 않았다.

## 한계
- **라벨러가 사람이 아니라 모델이다.** 이슈의 완료 기준("사람 2명 독립 라벨링 → 확정")은 채우지 못했고, 라벨은 provisional 이다. 사람 확인은 갈린 13건과 `not_found`/`build_error` 경계부터 하는 것이 효율적이다.
- 실호출은 반복 1회다.
- `--max-span 40` 으로 좁힌 94건이라 LogSage 전체(250건)를 대표하지 않는다.
