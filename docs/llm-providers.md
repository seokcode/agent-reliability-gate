# 모델·제공사 설정 (이슈 #324)

플랫폼 관리자가 모델 제공사(OpenAI, Upstage, Anthropic, OpenAI 호환 서버)를 등록하고, 호출 가능한 모델을 조회하고, 용도(교차 판정 등)에 모델을 지정한다. **LiteLLM 게이트웨이 동기화는 아직 없다**(아래 한계).

## 화면
웹 콘솔 왼쪽 메뉴 **모델 설정**(플랫폼 관리자에게만 보인다. 프로젝트가 하나도 없으면 첫 화면의 "모델·제공사 설정" 접기 항목).

1. **제공사 추가:** 종류, 이름, Base URL(자체 서버는 필수), API 키, 필요하면 허용·차단 패턴(예: `gpt-*`)을 넣는다. 항상 **꺼진 상태**로 저장되고 키는 다시 표시되지 않는다.
2. **연결 테스트:** 성공하면 조회된 모델 수, 실패하면 사유가 보인다.
3. **켜기:** 평가 프롬프트·응답이 해당 제공사로 전송된다는 확인을 거친다. 켜진 제공사의 모델만 "사용 가능한 모델"에 나온다.
4. **용도별 모델:** 메인 판정·교차 판정·기본 에이전트를 고르고 저장한다. 교차 판정이 메인과 같은 계열(모델 이름 접두어 기준)이거나 같은 제공사 연결이면 경고한다.

## API (`/v1/llm`, 플랫폼 관리자만, 쓰기는 CSRF 보호)
| 요청 | 내용 |
|---|---|
| `GET /kinds` | 지원 종류와 기본 주소 |
| `GET/POST /providers`, `PATCH/DELETE /providers/{id}` | 제공사 목록·등록·수정·삭제. 키는 본문으로만 들어오고 응답에는 설정 여부와 지문만 나간다 |
| `POST /providers/{id}/test` | 연결 테스트: 제공사의 모델 목록을 조회해 허용·차단 패턴을 적용하고 캐시한다. 실패 사유를 그대로 돌려준다 |
| `GET /models` | 켜진 제공사의 조회된 모델 |
| `GET /roles`, `PUT/DELETE /roles/{role}` | 용도 지정(`cross_judge`, `main_judge`, `default_agent`). 켜진 제공사에서 조회된 모델만 고를 수 있다 |

## 보안
- **키 암호화:** `arg/secretbox.py`(MultiFernet, 키 회전 가능). 마스터 키는 환경 변수 `ARG_SECRET_KEYS`(쉼표, 첫 번째가 암호화 키)로만 받고 K8s Secret 으로 넣는다. 없으면 등록을 거부한다(평문으로 저장하지 않는다). 암호문·평문은 응답, 감사 기록, 로그 어디에도 없다(시험으로 확인).
- **SSRF 방어:** `arg/netguard.py` — https 전용, 계정 정보 거부, 해석된 모든 주소 검사(사설·루프백·링크 로컬·메타데이터·CGNAT·IPv4 매핑 IPv6), 검사한 주소로 직접 연결(재바인딩 방어), 리다이렉트 불가, 종류별 허용 도메인. 사설 게이트웨이는 운영자가 `ARG_LLM_ALLOW_PRIVATE_HOSTS` 에 호스트를 명시해야 한다.
- **감사:** 쓰기는 `llm.provider.create|update|delete|test`, `llm.role.set|clear` 로 남는다. detail 에는 이름·바뀐 항목 이름·지문만 있다.
- **외부 전송 고지:** 제공사 응답에 "평가 프롬프트와 응답이 해당 제공사로 전송됩니다" 문구를 담았다(화면이 확인 문구로 쓴다).

## 교차 판정 용도가 실행에 적용되는 방식
실행을 시작할 때 `cross_judge` 지정을 읽어 평가 Job 에 넘긴다(`RunRequest.cross_judge`). **재배포 없이 다음 실행부터** 적용된다. 지정이 없거나 그 제공사가 꺼져 있으면 기존 Helm 값(`evalJob.crossJudge`)으로 되돌아간다. `main_judge`, `default_agent` 는 지정만 저장하고 **실행에는 아직 적용하지 않는다.**

## 한계 (구현하지 않은 것)
- **LiteLLM 게이트웨이와 동기화하지 않았다.** 등록한 제공사 키는 ARG 의 연결 테스트와 모델 조회에만 쓰인다. 평가 Job 이 실제로 부르는 게이트웨이에 그 제공사·키를 반영하려면 LiteLLM 의 런타임 모델 관리 API(`POST /model/new`, `POST /model/delete`)가 필요한데, 공식 문서상 이 API 는 **`store_model_in_db` 가 켜진 DB 모드에서만** 동작하고 응답 본문 형식은 문서에 없다. 즉 LiteLLM 을 DB 모드로 올리는 인프라 작업(별도 DB, 솔트 키)이 선행돼야 한다. 그 전에는 `gateway.litellm` 차트 값(상태 없음)으로 모델을 정한다.
- 와일드카드 등록(`openai/*`)은 LiteLLM 설정 쪽 기능이라 ARG 쪽에는 허용·차단 패턴(`allow_patterns`, `deny_patterns`)만 있다.
- 라우팅 설정(폴백·재시도), 사용량·비용 요약, 프로젝트별 허용 제공사 제한은 구현하지 않았다.
- 종류별 모델 목록 헤더(특히 Anthropic)는 시험에서 가짜 응답으로만 확인했고 **실제 제공사 호출로 확인하지 않았다.**
- 같은 키를 환경 변수 `ARG_SECRET_KEYS` 로 관리하는 방식이라, 마스터 키가 새면 DB 암호문도 풀린다. 외부 비밀 관리자 연동은 없다.

## 운영 배포 (Helm)
- 마스터 키 만들기: `python -c "from arg import secretbox; print(secretbox.generate_key())"` 결과를 Secret 에 넣는다(값은 채팅·저장소에 쓰지 않는다). 예: `kubectl -n arg-data create secret generic arg-secret-keys --from-file=keys=<파일>`.
- 값: `api.secrets.secretKeys.name=arg-secret-keys`. 클러스터 안 LiteLLM 을 제공사로 등록하려면 `api.llmAllowPrivateHosts` 에 그 서비스 호스트를 넣는다.
- 키를 회전하려면 새 키를 쉼표 앞에 추가하고(첫 번째가 암호화 키) 옛 키는 모든 제공사 키를 다시 저장한 뒤에 제거한다.
- **마스터 키를 잃으면 저장된 제공사 키를 복호화할 수 없다.** 키를 안전한 곳에 따로 백업한다.
