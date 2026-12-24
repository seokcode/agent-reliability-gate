# 설치 후 첫 사용 (Getting Started)

웹·API 흐름입니다. **클러스터 없이 명령줄만으로 첫 결과를 보려면 [quickstart-cli.md](quickstart-cli.md)** 를 먼저 보세요(설치 → `arg compare` → `arg gate` → `arg pr-check`, 모델 호출 없음).

로컬 Helm 설치([local.md](local.md))를 마쳤다면 아래 순서로 진행합니다. 서버 1대에 올리려면 [cloud/quickstart.md](cloud/quickstart.md), 다른 클라우드는 [cloud/](cloud/README.md), 코드 없이 흐름만 보는 체험은 [demo.md](demo.md)를 보세요.

> **참고:** 웹 UI는 **리뷰/승인 콘솔**입니다. 프로젝트·데이터셋·정책·런을 만드는 관리 UI는 의도적으로 제공하지 않습니다(#20). 이런 리소스는 REST API로 생성합니다.

## 1. 토큰 발급

사람은 아이디·비밀번호로 로그인하고(2절), API·CI 는 토큰을 씁니다. OIDC 는 아직 없습니다. 개발용 토큰은 다음으로 생성합니다.

```bash
python scripts/make_dev_tokens.py
```

`scripts/secrets/tokens.env`(git 제외)에 아래 값이 기록됩니다.

- `ARG_E2E_TOKEN_ADMIN` (전체 권한)
- `ARG_E2E_TOKEN_APPROVER` (승인 권한)
- `ARG_E2E_TOKEN_EVAL` (평가 실행)
- `ARG_E2E_TOKEN_VIEWER` (읽기 전용)

역할 위계: `viewer < evaluator < approver < admin`. `platform_admin`은 모든 프로젝트의 admin.

## 2. 첫 로그인 (부트스트랩 관리자)

ARG 를 배포하면 **관리자 계정이 자동 생성**됩니다(기본 식별자 `admin`, 랜덤 비밀번호). 비밀번호는 환경에 따라 아래에서 1회 확인합니다.

**클라우드/k8s (기본: `bootstrapAdmin.revealPassword=secret`)** — 비밀번호는 Secret 에 저장됩니다:

```sh
kubectl -n <namespace> get secret <release>-admin-bootstrap -o jsonpath='{.data.password}' | base64 -d; echo
```

**로컬/개발 (`bootstrapAdmin.revealPassword=console`)** — 부트스트랩 Job 로그(stdout)에 1회 출력됩니다:

```sh
kubectl -n <namespace> logs job/<release>-bootstrap-admin
```

그런 다음 웹을 열고 **아이디(`admin`)와 위 비밀번호**로 로그인합니다. **처음 로그인하면 비밀번호 변경 화면만 열립니다.** 임시 비밀번호를 현재 비밀번호로 입력하고 새 비밀번호(최소 8자)로 바꾼 뒤에 사용할 수 있습니다(#313, `docs/adr/0003-bootstrap-admin.md`). 이미 설치된 환경은 강제되지 않습니다. 재배포(helm upgrade)해도 계정이 이미 있으면 비밀번호는 **바뀌지 않습니다**(멱등). 이후 추가 계정은 웹 안에서 초대로 만듭니다.

- 식별자를 바꾸려면: `--set bootstrapAdmin.identifier=<원하는 값>`.
- 자동 생성을 끄려면: `--set bootstrapAdmin.enabled=false` 후 `arg user create-admin` 으로 직접 생성.
- CI·자동화용 **API 토큰**은 로그인 후 웹의 **API 키** 탭에서 발급합니다(로그인 화면에서 토큰을 입력하지 않습니다).

로그인 직후에는 프로젝트 목록이 **비어 있어** 화면이 비어 보입니다. 정상 동작입니다(3단계에서 데이터를 넣으면 채워집니다).

## 3. REST API로 데이터 시드

API 호스트의 `/docs`(OpenAPI)에서 직접 호출하거나 curl을 사용합니다. 인증은 `Authorization: Bearer <토큰>` 헤더입니다.

| 순서 | 엔드포인트 |
|---|---|
| 프로젝트 | `POST /v1/projects` |
| 데이터셋 | `POST /v1/projects/{slug}/datasets` |
| 정책 | `POST /v1/projects/{slug}/policies` |
| 런 | `POST /v1/projects/{slug}/runs` |

요청 본문 스키마는 `/docs`에서 확인하세요. 예시 데이터로 한 바퀴를 먼저 보려면 `python scripts/demo_seed.py --api <주소> --email admin --password <비밀번호>` 를 씁니다(pyyaml 필요, 모델 호출 없음).

> `arg` CLI(`run`/`convert`/`compare`/`report`/`review`/`gate`/`push-scores`/`publish`, 그리고 `pr-check`·`scan`·`web-check`)는 **파일 기반**(또는 대상 URL 점검)으로 동작하며, API 쪽 프로젝트·데이터셋·정책을 생성하지 않습니다. 로컬 파일 워크플로(실행→비교→게이트)에 쓰입니다.

## 4. 웹에서 확인

페이지를 새로고침하고 프로젝트를 선택하면 비교(comparisons)·결정(decisions)·승인(approvals)·리뷰 큐(review-queue)가 표시됩니다. 데이터셋/정책 승인과 결정 override는 승인자(approver) 이상 계정으로 수행합니다(데이터셋·기준값이 승인되기 전에는 결정이 `not_ready`로 막힘).

> **대시보드 탭**: 프로젝트의 최근 실행 상태, release 결정 분포·통과율·추이, 자주 위반된 규칙, 예외 승인 건수를 한눈에 봅니다(`GET /v1/projects/{slug}/decisions` 와 실행 목록 API 만 사용). 서버 지표(CPU·지연 등)는 보여 주지 않으며 그것은 `/metrics` 를 수집하는 관측 스택의 몫입니다([모니터링](monitoring.md)).

## 관련 자료
- [로컬 배포](local.md) · [클라우드 배포](cloud/README.md) · [체험(배포 아님)](demo.md)
- [운영 레퍼런스(결정 의미·흔한 실패)](runbook.md)
