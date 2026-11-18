# 결정 트리, 기준 답, 단계 판정

정답 라벨이 없어도 base 와 head 를 같은 기준으로 비교하기 위한 구성이다. 정의된 용어: **R**(규칙) → **M**(메인 모델) → **X**(교차 모델) → **H**(사람). 구현: `arg/tree/`, `arg/tiers.py`, `arg/refanswer.py`, `arg/human_queue.py`, `arg/answer_type.py`, `arg/refs_cmd.py`.

## 트리

- 루트에 가까울수록 일반적이고 근본적인 질문이고 내려갈수록 세부로 갈라진다. **리프가 라벨**이다. 후보 이름(라벨)은 사용자가 정한다(`labels`). 형식 설명과 예시: `arg/tree/schema.py`, `trees/example-ci-failure.yaml`(검증 전 예시, 4개 라벨).
- 노드는 질문 1개, 방법(`rule` 은 정규식, `model` 은 모델), 분기, 근거 규칙 출처(`source_rule`)를 가진다.
- 모델 노드의 답에는 **로그에서 가져온 인용**이 있어야 하고 로그에 실제로 있어야 유효하다(공백 정규화 뒤 부분 문자열). 없으면 그 답은 무효이고 경로가 거기서 멈춘다(라벨 없음).
- 같은 부모 아래 형제 리프가 `nearest`(가까운 후보)다. 두 모델이 형제 리프로 갈리면 `close`, 다른 가지로 갈리면 `disputed`.

| 명령 | 내용 |
|---|---|
| `arg tree check T.yaml` | 구조 검증(모델 호출 없음). id 중복, 분기 대상 없음, 순환, 깊이 상한, 도달 불가 노드, 라벨 집합 불일치, 후보 이름이 닿지 않는 경우, 정규식·템플릿 슬롯 오류는 **오류**(종료 코드 1). 자식 라벨 집합 겹침과 `source_rule` 없음은 **경고** |
| `arg tree summary T.yaml --cases C --split fix\|validation` | 케이스에 규칙 노드까지 돌려 라벨별 도달 건수, other 비율, 도달 0건 노드를 본다(모델 호출 없음). 수정은 수정용 분할로, 점수 주장은 검증용 분할로만 한다 |
| `arg tree draft --out T.yaml` | LLM 초안(+교차 검토 지적). **기본은 계획만 출력**하고 `--yes` 를 줘야 호출한다. 호출 전에 모델 사전 검증. 검증에 실패하면 오류를 붙여 1회 다시 생성, 그래도 실패면 멈춘다 |
| `arg tree approve T.yaml --by 이름` | 트리 지문·승인자·시각을 `T.yaml.approval.json` 에 기록. 승인 전이거나 승인 뒤 내용이 바뀌었으면 `check` 가 **경고만** 한다(판정은 막지 않는다) |

초안은 LLM 이 만들고 수정은 사람이 YAML 로 한다. 화면 편집기는 없다.

## 트리를 고친 PR (D-29)

트리 파일이 바뀐 PR 에서는 base·head 기준 답을 **같은 트리 하나**로 만들어 비교한다(트리 지문이 같으므로 비교 가능). `arg refs build --tree` 가 한 트리로 만들고 `refanswer.comparable` 이 지문 불일치를 비교 불가로 막는다. PR 점검(`arg pr-check`)에는 `ai_tree_changed` 항목이 트리 파일 변경을 warn 으로 표시한다. 사람 답은 노드 지문(`node_digest`) 단위로 저장해, 트리를 고쳐도 바뀌지 않은 가지의 답은 재사용하고 바뀐 노드를 지나는 답만 다시 묻는다.

## 단계 판정과 기준 답

`arg/tiers.py`: 규칙이 정하면 R. 아니면 메인 결과를 보고 **교차로 넘길 사유**(고위험 라벨, 근거 점수 0.20 미만, 형식 오류, 모호 라벨 `other`·`unspecified_failure`, 메인이 '가깝다'고 표시, jev 확률 미만)가 있으면 X. 조건은 설정으로 켜고 끈다(넓힌 조건의 교차 호출 비율은 **측정 전**이다: `tiers.cross_call_rate` 가 측정 함수).

기준 답 기록: `case_id, log_digest, label, nearest, path, status(exact|close|disputed|human|pending), source(user_label|human_review|model), tree_digest, label_set_digest`. 사용자 정답은 우선한다. 점수는 strict(게이트)와 lenient(허용 집합 안, 참고). base·head 는 같은 기준 답·트리 지문·라벨 집합이어야 한다.

| 명령 | 내용 |
|---|---|
| `arg refs build` | 케이스 + 메인(+교차) `arg run` 결과(+트리, 사용자 라벨)로 기준 답 파일 |
| `arg refs score` | 기준 답으로 한 실행의 strict/lenient 정확도(pending 은 분모에서 제외) |
| `arg refs queue` | 사람 질문 선별: base·head 답이 같으면 묻지 않음(영향 기반), 최악·최선 범위가 허용 하락에 걸칠 때만 묻기(`--max-drop-pp`), 같은 로그 지문은 한 번만, 저장된 사람 답 재사용(`--store`), 상한(`--cap`, D-2 임시 기본 20), 검토용 표본(`--sample`, D-7 임시 기본 5)과 오류율 추정용 무작위 표본 |
| `arg refs apply` | 사람 답을 반영(status human, source human_review) |

## 단답형과 서술형 (안건 4)

`arg/answer_type.py`: 선언(`AnswerSpec`)을 우선하고, 없으면 출력이 허용 값 하나로 파싱될 때 short, 아니면 narrative, 라벨 필드와 긴 설명이 섞이면 mixed(판정 근거를 결과에 남긴다). 서술형은 `arg/tree/extract.py` 가 고정 JSON 형식으로 노드별 답과 인용을 뽑아 같은 트리로 경로를 얻고, 기준 경로와 **처음 갈라지는 노드**를 기록한다. jev 는 `arg/judges_jev.py` 에 판정 로직(보정 확률 기준 채택/교차로 넘김, 상위 3개 후보, 보정 구간 계산)만 있고 **공급자는 연결하지 않았다**(공급자·14종 라벨 지원·가격·보정 상태가 미확인). 공급자를 주입하지 않으면 `JevNotConfigured` 로 멈춘다.

## 아직 없는 것 (측정·화면·DB)

- **대시보드 트리 보기·검토 화면:** 만들지 않았다. 새 화면은 구현 전에 설계안을 확인받는 규칙이다. 화면이 쓸 데이터는 `arg tree summary --json`(노드별 도달 건수·답별 건수, 도달 0건 노드, 라벨별 도달)에 있다.
- 사람 답의 DB 저장(2-5)은 파일(`HumanStore`)이고 DB 가 아니다. 결과 JSON 스키마에 기준 답·경로 필드(5-5)는 추가하지 않았다(사전 검증 결과도 결과 JSON 이 아니라 `<out>.preflight.json` 옆 파일이다: 배포 전 서버가 새 필드를 422 로 거부한다).
- **P1-0(트리 vs 한 번 호출 소량 비교), P7(150건 측정: 트리 vs 한 번 호출, 교차·사람 비율, jev)은 모델 호출이 필요해 실행하지 않았다.** 트리가 한 번 호출보다 낫다는 주장은 이 측정 전까지 하지 않는다. 결과가 어떻든 그대로 보고한다.
- 트리 초안 생성(`arg tree draft --yes`)도 호출 비용 승인 뒤에만 실행한다.
