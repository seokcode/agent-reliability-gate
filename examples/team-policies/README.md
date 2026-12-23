# 공개 예제: 고객 문의 분류 + 환불 도구 호출 에이전트 (#339)

ARG 원래 과제(CI 실패 원인 분류)가 아닌 과제 한 벌이다. 데이터는 모두 합성이다(실제 고객·로그 없음).

| 무엇 | 어디 |
|---|---|
| 평가 템플릿(합성 PII, 환불 도구 순서·별칭, 에이전트 행동 가드, 합성 키·카드번호, RAG 근거 충실도) | `checks/` |
| 조직 기본 정책 + 팀 정책(지원 엄격·비용 우선·관찰·에이전트 운영·제공자 허용 목록) + 정책 연결 | `policies/` |
| 데이터셋(24건)·저장된 base/head 출력·기대 판정 | `../../scenarios/<id>/`(`cases.jsonl`, `scenario.yaml` 의 `expected`) |

## 한 명령으로 재현(모델 호출 없음)

```powershell
arg scenario run scenarios --policy examples/team-policies/policies/org-baseline.yaml examples/team-policies/policies/team-support-strict.yaml examples/team-policies/policies/team-cost-sensitive.yaml examples/team-policies/policies/team-pilot-observe.yaml
```

기대 판정과 다르면 종료 코드 1 이다. CI 시험: `tests/test_team_policies_fb2.py::test_scenarios_reproduce_pre_registered_expectations`.

## 팀이 바꾸는 방법

- **정답 라벨**: `cases.jsonl` 의 `expected_label`. 바꾸면 데이터셋 지문이 바뀌어 다시 승인해야 한다.
- **채점 방식**: 정답 일치(`correctness`)는 그대로 두고, 팀 기준은 평가 템플릿(`checks/*.yaml`)으로 더한다. 정규식·정확 일치 목록·도구 호출 순서를 YAML 로 선언한다.
- **허용 하락 폭과 동작**: 팀 정책의 `rules.override`(예: `correctness` `max_drop_pp: 2.0`), `on_warn`, `severity`.
- **표본 크기(근거 부족)**: `sample_size`. 조직 기본은 나빠진 케이스 2건 미만인 정답률 하락을 '근거 부족, 승인 대기'로 낸다. 팀은 `min_worse_cases` 와 `on_inconclusive`(none | warn | require_approval | not_ready | fail)를 덮어쓸 수 있다(s12, s27).
- 작성법 전체: [docs/policy-authoring.md](../../docs/policy-authoring.md).

## 시나리오(실행 전에 기대 판정을 적었다)

| id | 근거 | 무엇을 보나 |
|---|---|---|
| s1 | 보안 뉴스: 클라우드 CLI 오류 응답이 에이전트에게 환경 정보를 요구(2026-12) | 품질 같아도 합성 PII 노출이면 모든 팀 차단 |
| s2 | 개발 뉴스: 에이전트가 운영 DB 를 지운 사례(HN 2026-04) | 필수 도구 호출 누락·금지 도구 호출은 그 검사를 켠 팀만 차단 |
| s3 | 개발 뉴스: LLM 가격 인하 흐름(2026-10) | 품질 유지 + 비용 40% 감소 → 비용 우선 팀만 '개선' 표시 |
| s4 | 개발 뉴스: Assistants API 종료와 Responses API 이전(2026-08) | 비용 8% 증가 → 비용 우선 팀만 차단 |
| s5 | 가상 | 토큰·비용 60% 증가 → 경고 통과 / 승인 대기 / 차단으로 팀마다 갈림 |
| s6 | ARG CI 데이터: 버전 올리기 PR 오탐(#284) | 정상 PR 은 모두 통과 |
| s7 | ARG CI 데이터: 모델 다운그레이드 차단(Z2, #255) | 분류 정답 하락은 모두 차단 |
| s8 | 가상 | 가격 모르는 새 모델 → 비용 우선 팀은 판단 불가, 다른 팀은 경고 |

표는 처음 8개다. s9~s33 은 각 폴더 `scenario.yaml` 의 `title`·`change` 에 적혀 있고, 어떤 검증 칸을 채우는지는 [시나리오 칸 표](../../docs/measurements/2026-12-21-scenario-gap-table.md)에 있다. s30~s32 는 합성이 아니라 실제 CI 로그에 대한 실제 모델 출력이다.
