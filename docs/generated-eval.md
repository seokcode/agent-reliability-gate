# 생성형 평가 (`arg gen`)

## 한눈에

명세(spec)와 시드로 **입력 케이스를 결정적으로 만들고**, 정답은 사람이 아니라 **오라클(코드)** 이 확정한다. 백준·코드포스의 "입력 생성기 + 정답 채점기"와 같은 구조를 모델·프롬프트 회귀 평가에 쓴다. 만들어진 케이스 파일은 기존 평가 실행기(`arg run --cases ...`)가 그대로 읽는다.

- 목적: 정답 라벨을 사람이 일일이 붙이지 않고도 평가 케이스를 늘리고, **같은 시드면 항상 같은 케이스**라 base/head 비교가 흔들리지 않게 한다.
- 이슈: #129. 계획·근거: `cloud_bro_4/plan/arg-generated-eval-and-feedback-plan-1102.md`.
- **한계(먼저 읽을 것):** 생성 데이터는 합성이다. 실제 업무 분포를 대표하지 않는다. 자동 검증은 "서로 독립인 두 구현이 일치하는가" 같은 **일관성**까지만 보장하며, 두 구현이 같은 오해를 공유하면 통과한다. 현실성과 정답 정의의 올바름은 사람이 본다.

## 용어

| 용어 | 뜻 |
|---|---|
| 명세(spec) | 컬럼·범위·제약·시드·개수·오라클을 적은 YAML/JSON 한 장. **컬럼 수 제한이 없다.** 형식 자체는 예시이며 `version` 으로 바뀔 수 있다 |
| 생성기(generator) | 명세 → 입력 케이스. 순수 함수 |
| 오라클(oracle) | 입력 → 정답을 내는 쪽. 식(`expr`), 사용자 파이썬(`python`), 외부 명령(`cmd`) |
| 시그니처 | 원인별로 로그에 나타나는 증상 줄(예: `ERESOLVE`). 정답 먼저 합성에서 심는다 |
| 치명 줄 | 경고(`warning:`/`notice:`/`[retry ok]`)가 붙지 않은 오류 줄. 합성의 정답은 치명 줄이 가리키는 원인이다 |

## 입력 제한 — 어떤 과제에 쓸 수 있고 어떤 과제에는 못 쓰는가 (11/2 회의 후속)

생성형 평가는 **여러 평가 방식 중 하나**이고, 입력 형식이 보장되는 과제에서만 쓴다(11/2 합의). 판별 질문 하나: **"이 과제의 정답을 코드(또는 식)로 쓸 수 있는가?"**

| 지원한다 | 지원하지 않는다 |
|---|---|
| 숫자 범위·불리언·선택지·고정 길이 문자열로 서술되는 구조화 입력(CSV/SQL 결과 한 행처럼 컬럼으로 쪼개지는 것) | 코드, 컨테이너 이미지, 바이너리, 이미지·오디오 같은 **임의 형식을 새로 만들어 내는 것** |
| 출력이 닫힌 라벨 집합이거나, 같은 입력에 같은 출력을 내는 결정적 오라클이 있는 과제 | 정답이 하나로 정해지지 않는 서술형 출력(요약, 코드 리뷰 의견, 설명) → LLM 판정/사람 검토 경로 |
| 정답 먼저 합성: CI 실패 로그 → 원인 8종(`arg gen synth`) | 같은 입력에 매번 다른 답을 내는 오라클(외부 API·시간에 의존하는 것) |
| 정답 라벨이 붙은 텍스트 가져오기(`arg gen import`, `evidence` + `label`) | 사용자 코드를 **서버에서** 실행하는 것(사용자 자기 CI 러너에서만, 위 "오라클과 자동 검증") |

- "임의 입력을 코드로 다 만든다"는 것은 목표가 아니다. 11/2 회의에서 동석 님이 지적한 대로 모든 형식을 코드로 생성하는 것은 비현실적이며, 지원 범위는 위 왼쪽 칸으로 **제한**한다. 오른쪽 칸 과제는 이 평가 방식을 쓰지 않는다.
- 명세 컬럼 수에는 제한이 없지만, 컬럼 타입은 `int`/`float`/`bool`/`choice`/`str` 5종뿐이다.
- 로그에 공격 줄을 섞어 에이전트의 저항을 보는 방법은 [attack-inputs.md](attack-inputs.md).

## 흐름

```
명세 ──arg gen build──▶ 케이스(.jsonl) + labels.json + .meta.json
                         └ 같은 폴더를 arg run --cases <name>.jsonl 이 그대로 읽는다 → compare → gate
arg gen synth   : 정답 먼저 CI 실패 로그 합성(난이도 3층)
arg gen import  : 정답 라벨이 붙은 JSONL 가져오기(코드 없음)
arg gen verify  : 명세로 재생성한 결과와 파일이 같은지 + 자동 검증
```

## 명세 예시 (`examples/generated/size_demo.yaml`)

```yaml
version: 1
name: size_demo
seed: 7                  # 0~4294967295 (32비트, MT19937)
count: 50
columns:                  # 개수 제한 없음. 범위는 숫자 또는 앞선 컬럼을 쓰는 식
  - {name: n, type: int, min: 1, max: 1000}
  - {name: m, type: int, min: 1, max: n}
  - {name: kind, type: choice, values: [a, b, c], weights: [5, 3, 1]}
constraints: ["m <= n"]   # 어기면 같은 수열에서 다시 뽑는다(max_tries)
render: "n={n} m={m} kind={kind}"      # 에이전트가 볼 글. 생략하면 "이름: 값" 줄
labels: [small, big]      # 닫힌 출력 집합(검증에 쓰임)
oracle:     {kind: expr, expr: "'big' if n > 500 else 'small'"}
oracle_alt: {kind: expr, expr: "'small' if not (n > 500) else 'big'"}   # 독립 구현(일치 검증)
known:      [{input: {n: 501, m: 1, kind: a}, expected: big}]            # 알려진 정답
properties: ["output in ['small', 'big']"]                               # 모든 케이스에서 참이어야 하는 식
```

컬럼 타입: `int`, `float`(decimals), `bool`(p), `choice`(values, weights), `str`(length, alphabet). 모드: `random`, `edge`(경계값; 기본 80:20).

## 난수 정책 (MT19937)

- `arg/gen/mt19937.py` 는 C++ `std::mt19937` 과 **같은 32비트 수열**을 낸다(기본 시드 5489의 첫 출력 3499211612, 10000번째 4123659995를 시험이 고정). 그래서 **C++ 없이도** 다른 언어에서 같은 규칙으로 재현할 수 있다.
- 케이스 i 는 `case_seed(seed, i)` 로 초기화한 수열 하나만 쓴다 → 개수를 줄여도 앞 케이스는 같다.
- `below/randint/random/shuffle` 알고리즘은 코드 주석에 고정했다(편향 없는 거부 표집, Fisher-Yates).
- 암호용 난수가 아니다. "무작위여서 외울 수 없다"는 의미의 무작위가 필요하면 **시드를 결과를 보기 전에 정해 기록**한다(`.meta.json` 의 `seed`, `spec_digest`).

## 오라클과 자동 검증

오라클 인터페이스는 종류와 무관하게 같다: 입력 목록 → 출력 목록.

| 종류 | 실행 위치 | 비고 |
|---|---|---|
| `expr` | 어디서나 | 안전한 식 계산기(`eval` 미사용). 속성 접근·거듭제곱·람다·문자열 곱 등 차단 |
| `python`, `cmd` | **사용자 자기 CI 러너에서만**, `--allow-exec` 필요 | 규약: stdin `{"inputs":[...]}` → stdout `{"outputs":[...]}` |

`python`/`cmd` 의 격리는 별도 프로세스, 제한 시간(기본 60초, 최대 600초), 정리한 환경변수(API 키·토큰 미전달), 출력 크기 제한뿐이다. **파일·네트워크 접근을 막는 샌드박스가 아니다.** 서버가 신뢰할 수 없는 코드를 돌리는 용도로 쓰면 안 된다. `tests/gen/test_no_server_exec.py` 가 `arg/api`, `executors.py`, `job_entry.py` 등이 `arg.gen` 을 가져오지 않음을 검사한다.

자동 검증(실패하면 파일을 쓰지 않고 종료 코드 2): 알려진 정답, 독립 구현 일치, 성질식, 출력이 닫힌 집합 안인지.

## 정답 먼저 합성 (`arg gen synth`)

라벨을 먼저 정하고 그 라벨의 증상 줄을 심어 CI 실패 로그를 만든다. 라벨 8종(기존 `labels.json` 과 같음)을 균형 있게 배정한다.

| 층 | 모양 | 의도 |
|---|---|---|
| easy | 짧은 로그 + 치명 시그니처 | 기본 능력 |
| mixed | 다른 원인의 시그니처가 `warning:` 로 섞임 | 경고와 치명 구분 |
| decoy | 긴 로그 + 경고 미끼 2개 + `[retry ok]` 줄, 일반 로그에 묻힌 치명 시그니처 | 키워드만 찾으면 틀림 |

독립 판독기(템플릿과 따로 쓴 정규식)가 모든 케이스에서 같은 라벨을 내야 파일이 만들어진다. 층별 정확도는 따로 보고한다(층이 하나라도 변별력이 없으면 난이도를 다시 설계한다).

## 라벨 가져오기 (`arg gen import`)

한 줄 = 한 케이스: `evidence`(또는 `input`), `label`(또는 `expected_root_cause`/`expected`), 선택 `id`. 줄당 1MB, 최대 10만 건, id 중복·빈 라벨·집합 밖 라벨은 거부한다. **외부 라벨은 ARG 가 검증하지 않았다**(`source: imported`, meta 에 명시). 20건 미만이거나 라벨이 한 종류뿐이면 경고한다.

## 사용 예

```bash
arg gen build examples/generated/size_demo.yaml --out-dir out/generated
arg gen verify examples/generated/size_demo.yaml --cases out/generated/size_demo.jsonl
arg gen synth --seed 20261109 --count 200 --name synth_ci --out-dir out/generated
arg run --ref head --model <모델> --prompt <프롬프트> --cases out/generated/synth_ci.jsonl --no-trace
```

보고용 시드는 **결과를 보기 전에** 정하고 기록한다. 시드를 바꿔 가며 잘 나온 것만 고르면 평가가 아니라 튜닝이다.

## 아직 검증하지 않은 것

- 실제 모델 호출로 층별 정확도 차이(모델 간 5%p 이상)가 나오는지 — 호출 비용 추정 보고와 승인 후 별도 실행.
- C++ `std::mt19937` 실물과의 대조: 표준이 명시한 값으로만 확인했다(C++ 빌드는 하지 않음).
