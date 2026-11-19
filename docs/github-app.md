# GitHub App: PR 의 CI/CD 실패를 받아 원인을 분류한다

ARG GitHub App 을 저장소에 설치하면, PR 의 워크플로가 실패했을 때 ARG 서버가 실패 job 의 로그를 읽어 원인 라벨을 정하고 **PR 코멘트 1개를 갱신**한다. 사용자의 저장소에 워크플로 파일을 넣지 않고, PR 의 코드를 ARG 서버에서 실행하지 않는다(로그만 읽는다).

구현: `arg/github_app/`(웹훅·인증·클라이언트·로그·분류·코멘트·저장소·처리 흐름), 라우트 `POST /github/webhook`(`arg/api/github_routes.py`), 테이블 3개(마이그레이션 0017).

## 처리 흐름

1. GitHub 가 `workflow_run`(action `completed`) 웹훅을 보낸다.
2. 서명(`X-Hub-Signature-256`, HMAC-SHA256)을 검증한다. 틀리면 401 이고 아무것도 하지 않는다(통과하기 전에는 본문도 해석하지 않는다).
3. `X-GitHub-Delivery` 가 이미 처리한 값이면 무시한다(`github_deliveries`).
4. `conclusion` 이 `failure`·`timed_out` 이 아니면 종료한다. 연결된 PR 을 찾는다(없으면 커밋으로 조회, 그래도 없으면 분류·저장만 한다).
5. App 비공개 키로 JWT(RS256, 유효 9분)를 만들고 설치 토큰을 받는다. 토큰은 메모리에서만 쓴다.
6. 실패 job 목록(`filter=latest`)과 각 job 로그를 받는다. 로그 다운로드는 302 리다이렉트이고 주소는 1분 뒤 만료된다(GitHub 문서로 확인). 리다이렉트 주소는 **토큰 없이** 받는다.
7. 로그에서 비밀값처럼 보이는 문자열을 가리고(`arg/github_app/logs.py`), 실패 구간만 잘라 DB 에 저장한다. 가린 뒤에 자른다.
8. **모델 사전 검증**(`arg/preflight.py`)을 한다. 멈춤이면 분류하지 않고 코멘트에 "모델 검증 실패로 분류하지 않음"과 사유를 적는다.
9. 분류한다: `classify-p1` 프롬프트로 메인 모델 1회, 단계 판정(`arg/tiers.py`)이 교차를 요구하면 교차 모델 1회.
10. DB 에 저장하고 PR 코멘트를 만들거나 갱신한다(본문의 마커로 기존 코멘트를 찾아 갱신, 새로 쌓지 않는다).

## 설정(환경 변수, 값은 저장소·로그에 쓰지 않는다)

| 이름 | 용도 |
|---|---|
| `ARG_GITHUB_WEBHOOK_SECRET` | 웹훅 서명 검증 |
| `ARG_GITHUB_APP_ID` | App id |
| `ARG_GITHUB_APP_PRIVATE_KEY` 또는 `ARG_GITHUB_APP_PRIVATE_KEY_FILE` | 비공개 키(PEM). 서명에 `cryptography` 가 필요: `pip install "arg-gate[github-app]"` |
| `ARG_GITHUB_APP_MODEL`, `ARG_GITHUB_APP_CROSS_MODEL` | 메인·교차 모델(기본 `solar-pro4`, `gpt-6-luna`) |
| `ARG_GITHUB_APP_FORK_COMMENT=1` | fork PR 에도 코멘트(기본 끔, 아래 D-1) |
| `ARG_GITHUB_APP_MAX_JOBS` | 한 실행에서 분류할 실패 job 상한(기본 5) |
| `ARG_PUBLIC_ORIGIN` | 코멘트의 대시보드 링크 기준 |

## 권한 (최소 권한부터)

| 단계 | 권한 | 용도 |
|---|---|---|
| 1 | Actions 읽기, Pull requests 쓰기, Metadata 읽기 | 로그 수집, PR 코멘트 |
| 2 (선택) | Checks 쓰기 | 체크 실행과 주석 |
| 3 (필요가 확인될 때만) | Workflows 쓰기 | 워크플로 파일 생성 |

**확인 상태(2026-11-18, GitHub REST 문서):**
- 확인함: 로그 다운로드는 302 이고 링크는 1분 뒤 만료. job 목록의 `filter` 는 `latest`(기본)·`all`. 모든 PR 은 이슈이고 PR 코멘트는 이슈 코멘트 엔드포인트로 만든다.
- **미확인:** 위 엔드포인트 문서 페이지에는 App 권한 이름·수준이 적혀 있지 않다(읽기 권한이 있으면 쓸 수 있다는 문장만 있다). 그래서 "Pull requests 쓰기"가 맞는지 "Issues 쓰기"인지는 테스트 저장소에 설치해 실제로 확인해야 한다. 코드는 권한이 없으면 403 을 `PermissionError` 로 알린다.
- **미확인:** GitHub 쪽 로그 보관 기간(그래서 수집 시점에 마스킹한 구간을 복사해 저장한다), 웹훅 재전송 규칙.

## 설치 절차 (사용자가 직접 해야 하는 부분)

GitHub App 만들기는 GitHub 웹에서 로그인한 사용자의 확인(저장소·계정 선택, 비공개 키 내려받기)이 필요해서 ARG 가 대신 하지 않는다.

1. `deploy/github-app/manifest.json` 의 `REPLACE-WITH-YOUR-ARG-HOST` 를 공개 HTTPS 주소(예: 운영 `https://<IP>.nip.io`)로 바꾼다. 웹훅 주소는 `<주소>/github/webhook` 이다.
2. GitHub -> Settings -> Developer settings -> GitHub Apps -> New GitHub App 에서 매니페스트 값대로 만든다(또는 매니페스트 흐름 사용). 웹훅 비밀값을 정한다.
3. App id 를 적어 두고 비공개 키(.pem)를 내려받는다. **키 파일은 저장소·채팅에 올리지 않는다.**
4. 서버에 환경 변수로 넣는다(K8s Secret): `ARG_GITHUB_WEBHOOK_SECRET`, `ARG_GITHUB_APP_ID`, `ARG_GITHUB_APP_PRIVATE_KEY_FILE`(Secret 마운트 경로), 모델 키는 기존 게이트웨이 설정을 따른다.
5. 대상 저장소에 App 을 설치하고, 일부러 실패하는 워크플로를 PR 에서 돌려 코멘트가 1개 붙는지 확인한다(완료 기준, 4.7).

매니페스트의 권한은 `pull_requests: write` 와 `issues: write` 를 **둘 다** 넣었다. PR 코멘트에 어느 쪽이 필요한지 문서에 적혀 있지 않아서(위 '미확인')이며, 설치 후 확인되면 불필요한 쪽을 뺀다(최소 권한 원칙).

## Kubernetes(Helm) 배포

차트(`deploy/helm/arg`)가 GitHub App 을 지원한다(기본 꺼짐). 켜면 API 파드에 환경 변수·비밀 마운트가 생기고 Ingress 에 `/github` 경로(API 로)가 추가된다. 웹훅 주소가 웹 앱이 아니라 API 로 가야 하기 때문이다.

1. Secret 을 릴리스 네임스페이스에 만든다. 값은 셸 기록·채팅에 남기지 않는다(파일에서 읽는다):

```bash
kubectl -n <릴리스 네임스페이스> create secret generic arg-github-app   --from-file=private-key.pem=<App 비공개 키 파일>   --from-file=webhook-secret=<웹훅 비밀값을 담은 파일>   --from-file=gateway-key=<모델 게이트웨이 키를 담은 파일>
```

2. values 로 켠다:

```yaml
api:
  githubApp:
    enabled: true
    appId: "<App id>"
    gatewayUrl: "https://api.upstage.ai"   # 또는 api.upstage.ai 와 다른 분류용 게이트웨이. api.upstream.litellmBaseUrl 이 있으면 그 값을 쓴다
    model: solar-pro4
    crossModel: ""        # 같은 게이트웨이에서 쓸 수 있는 교차 모델. luna 는 OpenAI 라 Upstage 게이트웨이에서는 못 쓴다 -> 비우면 교차 없이 분류한다
```

3. 외부 HTTPS(GitHub API, 모델 게이트웨이) egress 는 기존 `networkPolicy.externalEgressPorts`(기본 443, 사설 대역 제외) 규칙이 이미 연다. 이 값을 비우거나 좁혔다면 GitHub API 와 게이트웨이 주소가 허용되는지 확인한다.
4. 웹훅 주소는 `https://<ingress.host>/github/webhook` 이고, `api.publicOrigin`·TLS 가 설정돼 있어야 GitHub 가 호출할 수 있다.

시험: `tests/test_helm_chart.py`(환경 변수·비밀 마운트·`/github` 경로·기본 꺼짐·필수 값). **실제 클러스터에는 설치해 보지 않았다.**

## 보안

- 서명이 틀린 요청은 거부한다. 비밀값이 설정되지 않았으면 503 이다(서명 없이 받지 않는다).
- 로그는 신뢰할 수 없는 입력이다. 로그 속 지시문이 판정 모델에 영향을 주는지는 기존 `attack_resistance` 지표 체계로 따로 본다(이 처리 흐름에서 측정하지 않았다).
- 마스킹 순서 주의: 기존 `checklist.mask` 를 먼저 적용하면 PEM 헤더가 바뀌어 비공개 키 본문이 남는 결함이 시험에서 발견되어, 이 모듈의 패턴을 먼저 적용하도록 고정했다.
- 설치 저장소별 데이터는 `github_installations.project_id` 로 프로젝트에 연결한다(자동 등록 시 비어 있다. 프로젝트 연결 화면·API 는 아직 없다).

## 한계와 결정 대기

- **D-1(fork PR 코멘트):** 기본은 분류·저장만 하고 코멘트를 게시하지 않는다(임시 기본값, 테스트 때 확정).
- 웹훅을 요청 안에서 동기로 처리한다. 모델 호출이 길어 GitHub 의 응답 제한(10초)을 넘기면 GitHub 가 실패로 표시하고 재전송할 수 있다. 중복은 전달 기록과 (run, job) 고유 제약으로 막는다. 큐·백그라운드 처리는 아직 없다.
- 실제 GitHub 에 설치해 확인하지 않았다(시험은 가짜 http·가짜 모델). 공개 주소(Zadara K3s HTTPS)와 배포·테스트 저장소 설치는 사용자 승인 후 한다.
- 대시보드 PR 화면(두 경로 결과를 PR 로 묶어 표시)은 만들지 않았다. 새 화면은 설계안 확인 뒤 만든다.
- 경로 1(프롬프트 출력 평가)과 경로 2 결과를 하나의 코멘트로 합치는 것(S-8)은 아직 없다. 각각 별도 코멘트다.
