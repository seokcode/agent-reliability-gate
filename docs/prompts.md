# 프롬프트 공개와 템플릿 (쉬운 말로)

ARG 가 모델에 보내는 프롬프트는 **숨기지 않고 공개**한다. 권장 프롬프트가 기본으로 들어 있고, 사용자는 구획 단위로 바꿀 수 있다.
다만 **바꾸면 우리가 잰 정확도·형식 성공률이 더는 유효하지 않고, 이전 결과와 비교할 수 없다.** 막지는 않고 알려 준다.

## 1. 왜 공개하는가
- ARG 는 "결과를 믿을 수 있는가"를 파는 도구다. 판정 기준을 사용자가 읽을 수 없으면 믿을 근거가 없다.
- 프롬프트는 사용자가 자기 게이트웨이와 자기 API 키로 호출할 때 그대로 나가므로, 어차피 사용자 쪽에서 볼 수 있다(숨길 수 없다).
- 프롬프트를 비공개로 두는 대신, **무엇이 검증됐고 무엇이 아닌지**를 분명히 한다(아래 지문·검증 기록).

## 2. 어떤 프롬프트가 있나
| id | 용도 | 파일(`arg/prompts/templates/`) | 기본 지문 |
|---|---|---|---|
| `classify-p1` | 참조용 CI 실패 로그 분류 프롬프트(14라벨). 벤치마크의 P1(`p1_xml_v4`)과 같은 내용 | `classify_p1.txt` | `931174f922c65894` |
| `judge-evidence` | Evidence(근거 인용) 판정 기준(DeepEval GEval 의 criteria) | `judge_evidence.txt` | `5e807e46ac32a0ee` |
| `judge-recheck` | 교차 판정이 갈릴 때 한 번 더 묻는 질문(`--cross-recheck`일 때만) | `judge_recheck.txt` | `29dda460a0df1c3b` |

- `arg prompt list` 로 id·구획·지문을 본다. 판정 프롬프트 묶음(`judge` = criteria + 재검토 질문)의 권장 지문은 `8ae8f85cfe55f22b` 다.
- **한계:** GEval 이 criteria 를 감싸는 DeepEval 내부 문구는 DeepEval 코드에 있고 여기서 바꿀 수 없다. 우리가 공개·변경할 수 있는 것은 criteria 와 재검토 질문이다.
- 사용자의 **에이전트 프롬프트**(평가받는 대상)는 원래 사용자 것이고 ARG 는 건드리지 않는다. `classify-p1` 은 바로 써 볼 수 있는 참조용 권장 프롬프트다.

## 3. 구획: 바꿀 수 있는 곳과 잠긴 곳
| 구획 | 바꿀 수 있나 | 이유 |
|---|---|---|
| (분류) `goal`, `situation`, `categories`, `boundaries`, `how_to_read`, `examples_intro`, `examples` | 가능 | 역할·지시, 라벨 정의, 경계·판단 순서, 예시 |
| (분류) `output` | **잠금** | 출력 형식(JSON). 결과 파서가 이 형식에 의존한다 — 바꾸면 조용히 틀린 결과가 나온다 |
| (분류) `log` | **잠금** | 로그 자리(`{LOG}`). 로그는 **지시가 아니라 데이터**로만 들어가야 한다(프롬프트 인젝션 방어) |
| (판정) `criteria`, `intro`, `guidance` | 가능 | 판정 기준과 재검토 지시문 |
| (판정) `criterion`, `evidence_blocks`, `answer_format` | **잠금** | 로그·출력·판정 자리와 `VERDICT: YES/NO` 답 형식 |

- **라벨 목록(14종) 자체는 바꿀 수 없다.** 라벨 이름은 그대로이고 정의 문구와 예시만 바꾼다(`categories` 에서 라벨이 빠지거나 모르는 라벨이 생기면 거부).
- 로그 자리 `{LOG}` 는 잠금 구획에 정확히 한 번만 있어야 한다. 수정 가능 구획에 `{LOG}`·`{evidence}`·시스템 자리 `{{log}}` 등을 쓰면 거부한다.
- 템플릿 값이 치환될 때 **치환된 값 안의 `{{...}}` 는 다시 읽지 않는다**(로그·출력 안의 문자열이 템플릿으로 해석되지 않는다).

## 4. 바꾸는 방법
바꿀 구획만 적은 파일을 만든다(`#@@ section 이름` 줄 아래에 본문). 예: 라벨 경계 문구만 바꾸기 — `my_boundaries.txt`

```
#@@ section boundaries
## boundaries (when two categories look alike)
- permission_denied vs missing_secret_or_config: ... (내 조직의 기준)
```

```bash
arg prompt diff classify-p1 my_boundaries.txt        # 권장본과 어디가 다른가
arg prompt validate classify-p1 my_boundaries.txt    # 잠금·로그 자리·라벨 14종·변수 검사(문제가 있으면 종료 코드 1)
arg prompt render classify-p1 --override my_boundaries.txt   # 최종 프롬프트 미리보기(로그 자리는 예시 로그)
arg run --ref head --model solar-pro4 --prompt classify-p1 --prompt-override my_boundaries.txt ...
arg run ... --judge-prompt my_judge.txt              # 판정 프롬프트(criteria·재검토 지시문)를 바꿀 때
```
- 수정 가능 구획 안에 `{{team}}` 같은 변수를 쓰고 `--prompt-var team=platform` 으로 채울 수 있다(채우지 않으면 거부).
- 구획 표시는 `#@@ section 이름 [locked] [nonl] [sp]` 이고, `#@@ ` 로 시작하는 줄은 렌더링에서 빠진다. 전체 템플릿 파일(`arg prompt show 대상`)을 그대로 복사해 고쳐도 된다.
- 직접 만든 프롬프트 파일(`--prompt 이름` + `이름.txt`)은 예전처럼 쓸 수 있다. `--prompt-override` 는 내장 템플릿에만 쓴다.

## 5. 바꾸면 달라지는 것
1. **실행 시작에 한 번 안내한다.**
   `[프롬프트 안내] 권장 프롬프트가 아닙니다. 정확도·형식 성공률이 보장되지 않고 이전 결과와 비교할 수 없습니다 (바뀐 곳: ...)`
2. **결과 JSON 에 기록한다**(선택 필드, 예전 결과와 호환).
   - 분류: `run.agent.prompt_template`, `prompt_digest`, `prompt_sections`(구획별 지문), `prompt_recommended`, `prompt_changed_sections`
   - 판정: `run.evaluator.judge_prompt_digest`, `judge_prompt_sections`, `judge_prompt_recommended`, `judge_prompt_changed_sections`
3. **판정 프롬프트 지문이 다른 두 결과는 비교 불가**로 표시한다(LLM 판정 지표는 판정 기준이 바뀌면 직접 비교할 수 없다). 기록이 없는 예전 결과는 권장 판정 프롬프트로 돌린 것으로 본다.
   분류 프롬프트가 다른 것은 막지 않는다 — PR 에서 프롬프트를 고쳐 쓰는 것이 정상 사용이고, 기존 규칙대로 이름·해시가 다르면 알려 준다.
4. **정확도는 보장되지 않는다.** 아래 검증 기록은 권장본(기본 렌더)에서만 유효하다. 바꾼 프롬프트는 같은 정답 세트로 다시 재야 한다.

## 6. 기본 렌더는 검증된 프롬프트와 바이트 단위로 같다
템플릿을 기본값으로 렌더한 결과는 검증에 쓴 프롬프트와 **바이트 단위로 같고 지문이 같다**(`tests/test_prompts.py`가 보장):
- 분류: `classify-p1` 의 지문 `931174f922c65894` = 벤치마크 `p1_xml_v4.txt`(CRLF 표기 차이는 지문이 같은 내용으로 본다)
- 판정 기준: 예전 `EVIDENCE_CRITERIA` 문자열과 같다, 재검토 질문: 예전 하드코딩 함수 출력과 같다(여러 입력으로 비교)
템플릿 파일을 고치면 이 테스트가 깨진다 = **검증 결과가 더는 유효하지 않다는 신호**이므로, 권장 프롬프트를 바꾸려면 재측정과 이 문서의 검증 기록 갱신이 함께 필요하다.

## 7. 검증 기록 (권장 템플릿 버전마다, 정답 세트·지문·기준을 항상 함께 적는다)
숫자는 **어떤 정답 세트와 어떤 지문에서 잰 값인지**와 함께만 인용한다. 정답이 바뀌면 같은 모델 출력도 점수가 달라진다.

정답 세트(`cloud_bro_4/data/external/gha/bench/regression_test/`, 150건, 14라벨):

| 파일 | 지문 | 정답 기준 |
|---|---|---|
| `cases_regression_v2.jsonl` | `e103e24f5d324224` | 5모델 합의(≥75%, ≥4표)만 |
| `cases_regression_v2_human.jsonl` | `d244c6a38912b3e1` | 합의 + 사람 감사 30건 반영 |
| `cases_regression_v2_final.jsonl` | `fcbb35c448cf57c2` | 사람 감사 62건(30+32) + C안 충돌 16건(Claude 판정) 반영 |
| `cases_regression_v2_final2.jsonl` | `b662e7362df3b6b8` | final + D층 무작위 20건 검토 반영(2건 변경, Claude 판정) |

`classify-p1`(권장, 지문 `931174f922c65894`) — 모델 solar-pro4, 반복 3회:

| 평가 | 정답 세트(지문) | 결과 | 출처 |
|---|---|---|---|
| 150건 전체 base 정확도 | v2 합의 (`e103e24f5d324224`) | 93.1% | `reports/18_새정답_오류율과_퇴행주입_재판정.md` |
| 같은 출력 | v2_human (`d244c6a38912b3e1`) | 85.6% | 같은 보고서 |
| 같은 출력 | v2_final (`fcbb35c448cf57c2`) | **82.4%** (감사 62건 68.3%, 감사 밖 88건 92.4%) | 같은 보고서 |
| 감사 62건 | v2_final (`fcbb35c448cf57c2`) | 69.4% [57.0, 79.4] | `reports/17_C안_프롬프트_재측정.md` |
| 감사 62건 | 옛 사람 반영(C안 이전, 충돌 16건 미반영) | 50.0% | `reports/15_프롬프트_규칙_추가_효과.md` |
| 감사 밖 합의 20건(회귀 확인) | 합의 | 18/20 | `reports/17_C안_프롬프트_재측정.md` |
| 어려운 경계 33건 | 합의(벤치마크 33건) | 78.8%, 형식 성공 100% | `reports/02_비용·속도·정확도_리포트.md` |

- 판정 프롬프트(`judge-evidence`, `judge-recheck`) 권장본의 성능은 **판정 모델 구성(`docs/judges.md`)**과 함께 읽어야 한다. 재검토 질문은 같은 제공사 구성에서 오판 포착률을 떨어뜨려(28.5% → 3.1%, `reports/14_교차판정_재검토_규칙_검증.md`) **기본을 꺼 둔다**.
- 현재 정답의 한계: 감사한 82건(62 + D층 20)을 뺀 나머지 68건은 모델 합의 그대로이고, 150건 전체의 정답 오류는 점추정 약 20%(범위 17~30%)로 추정한다(`reports/18`, D층 검토 반영). 정답 중 사람이 아니라 Claude 가 판정한 라벨이 있다(`gold_source` 필드: `+claude-c`, `claude-D`).

### 채택하지 않은 변형(효과 없음)
같은 정답 세트(v2_final, `fcbb35c448cf57c2`)의 감사 62건, solar-pro4, `reports/17` 기준:

| 변형 | 내용 | 결과 | 결론 |
|---|---|---|---|
| P2 | 사용자 규칙(에러 여러 개·exit code 1만, 에러 우선 등)을 라벨 정의에 추가 | 67.7% (P1 69.4%) | 채택하지 않음 — 효과 없음 |
| P3 | P2 + "에러 표식이 종료 코드 줄뿐이면 unspecified_failure" | 71.0% | 채택하지 않음 — P1 대비 우연과 구분되지 않음(표본 62건) |
| P4 | P1 + C안 문구(설명이 있으면 other, 종료 코드뿐이면 unspecified_failure) | 66.1% (새로 틀림 2, 새로 맞힘 0, p=0.5) | 채택하지 않음 — P1 이 이미 C안 구분을 따른다 |

## 8. 라벨 정의의 단일 출처와 어긋나는 부분
`arg/datasets/labels.py`(TAXONOMY, BOUNDARIES)는 한국어 문서·사람 감사 도구용 정의이고, 검증된 프롬프트 P1 은 영어 문구다. 둘의 표현은 같지 않다.
- **검증된 P1 을 우선한다**(프롬프트를 `labels.py` 에서 생성하면 검증된 문구가 바뀌어 기존 결과의 지문이 깨진다).
- 대신 `validate` 가 **프롬프트의 라벨 이름 14종이 `labels.py` 와 같은지** 검사해 정의가 서로 다른 라벨 목록으로 갈라지는 것을 막는다.
- 경계 문구를 프롬프트에 반영하자는 제안은 `docs/labels.md` 의 '프롬프트 반영 제안(미적용)' 절에 있다. 적용하려면 위 방법으로 구획을 덮어써서 **재측정**한 뒤 권장본을 바꾼다.

## 9. 한계와 후속 과제
- 사용자 덮어쓰기의 효과는 우리가 보장하지 않는다. 바꾼 프롬프트는 자기 정답 세트로 재야 하고, `arg policy calibrate`(`docs/policy-calibration.md`)로 임계값도 다시 보정하는 것이 좋다.
- 템플릿은 가벼운 자체 치환이라 조건문·반복이 없다(필요하면 구획을 나눈다).
- 라벨 목록(14종) 자체를 사용자가 바꾸는 기능은 영향 범위(판정·정책·화면)가 커서 이번에 열지 않았다.
- GEval 이 criteria 를 감싸는 DeepEval 내부 문구는 우리가 바꿀 수 없다.
