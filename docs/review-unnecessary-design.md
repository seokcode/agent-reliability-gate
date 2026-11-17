# 불필요한 설계

- 검토 대상: `arg-agenda-1to5-plan-1116.md` (2026-11-16, 개발 담당 작성)
- 기준: ARG 제품 정의, 저장소 기존 결정, 데모 일정(11/28)

---

## 1. 게이트웨이 중계와 키 보관 (D-24, SEC-1~8)

로드맵은 ARG 서버가 모든 AI 호출을 중계하는 게이트웨이가 되고, 사용자별 제공사 키를 DB에 암호화해 보관하는 설계.

불필요한 이유:

- **추적이 목적이면 키 보관은 필요 없다.** 호출 결과, 모델 이름, 토큰, 비용, 지연은 응답 헤더나 결과 JSON으로 얻을 수 있다. 키는 모델을 호출하는 순간에만 필요. ARG의 주 역할은 판정·비교.
- **이미 게이트웨이가 있다.** 현재 구조는 모델 호출을 사용자의 OpenAI 호환 게이트웨이(LiteLLM 프록시 등)가 맡고, ARG는 결과를 받아 판정. `docs/model-gateway.md`에 "provider 전용 코드 없음"으로 의도적 설계.
- **결정 문서와 정면 충돌.** `docs/decisions/2026-11-16-scope.md` §4: "ARG는 모델 비용을 대신 내거나 키를 대신 보관하지 않는다."
- **보안 부담.** 봉투 암호화, 마스터 키 관리, 키 유출 방어, SSRF 방지를 ARG가 전부 떠안아야 함. 게이트웨이(LiteLLM)가 이미 하는 일.

제안: D-24 제외. ARG는 사용자 게이트웨이 앞에 서지 않고, 응답 헤더·결과만 받아 기록. SEC-1~8 중 키 보관·게이트웨이 보안 부분도 함께 제외.

---

## 2. 이미 있는 것을 새로 만드는 것

로드맵에 "신규 구현"으로 적힌 것 중 상당수가 이미 코드에 있음. 기존 코드를 확장하는 방향으로 가면 일정이 줄어든다.

| 로드맵 항목 | 이미 있는 것 | 파일 |
|---|---|---|
| S-1 프롬프트 등록·버전 자동 | `Prompt`/`PromptLabel` (버전 불변 스냅샷, 자동 버전 부여) | `arg/db/models.py:313` |
| SEC-2 API 키 범위·만료·폐기 | `ApiKey`의 `scope`, `expires_at`, `revoked_at` | `arg/db/models.py:228` |
| D-18 일별 사용량 집계 | `arg/usage.py`(day/week/month), `arg/api/usage_rollup.py` | 해당 파일 |
| D-18 Usage 화면 | `frontend/src/UsageScreen.tsx` | 해당 파일 |
| SEC-6 키 관리 화면 | `frontend/src/ApiKeysScreen.tsx` | 해당 파일 |
| S-6 사용자 저장소용 워크플로 템플릿 | `examples/github-actions/arg-pr-check.yml` | 해당 파일 |
| 2-5 사람 검토 큐·사람 답 저장 | `AnnotationQueue`/`AnnotationQueueItem` | `arg/db/models.py:274` |
| 5-7 데이터 분할 | `arg/splitting.py` | 해당 파일 |
| SEC-4 SSRF 방어 | `arg/netpin.py` (DNS rebinding 방지) | 해당 파일 |
| 안건 4 단답/서술 구분 | `router.choose_method` | `arg/router.py` |

---

## 3. 결정 트리 전체 (안건 5)

로드맵은 트리 초안 생성(LLM), 교차 검토, `arg tree check`, 노드 단위 단계 판정, 서술 추출, 대시보드 가로 트리 화면을 모두 구축한 뒤 P7에서 효과 측정. 효과를 재기 전에 구축하는 순서가 뒤집혀 있음.

제안: 소량 비교(트리 vs 한 번 호출)를 먼저 하고, 이점이 확인되면 구축 진행.

---

## 4. 사전 검증 5가지 판정과 식별자 규칙 파일 (8-1)

로드맵 8-1.7에서 "제공사가 별칭만 돌려주면 `mismatch`를 잡을 수 없다"고 스스로 적고 있음. 현재 제공사(Upstage)가 이에 해당. 효과가 큰지 먼저 확인 필요.

제안: 기존 `key_status`, `check_gateway`(`arg/setup_cmd.py`), 응답 식별자 기록만 유지.

---

## 5. 경로 3 운영 호출 기록·표본 평가·알림 (8-4, O-1~O-8)

운영 관측은 Langfuse 등 관측 도구의 영역. `arg/usage.py` docstring: "지출 관리 제품이 아니다. 알림은 게이트웨이 영역."

제안: 운영 trace를 읽어 와서 표본을 데이터셋으로 바꾸고 A 게이트에 넣는 방식으로 축소. 알림은 제외.

---

## 6. PyPI 이름 변경·TestPyPI (8-2)

라이선스가 아직 미정(`docs/license-notes.md` #6). 라이선스 확정 전에 게시 절차를 진행하면 순서가 맞지 않음.

제안: 라이선스 확정 후 진행. 데모의 "설치 과정"은 `pip install git+…`나 기존 이미지로 충분.
