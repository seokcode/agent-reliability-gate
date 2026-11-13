# 인프라 설계 (Kubernetes 기준, 멀티클라우드 중립 core)

이 문서는 ARG의 **provider 무관 인프라 설계**다. 어느 클라우드(또는 로컬)에서나 동일한 아키텍처·차트 계약·보안 경계를 정의한다. 특정 클라우드에서만 다른 점(인스턴스 생성, 네트워크/방화벽, 레지스트리, 볼륨 타입, egress 특이사항)은 [providers/](cloud/README.md)에서 다루고 이 문서에 박지 않는다.

각 항목은 **구현됨**(코드·차트·시험이 있고 확인), **설계만**(문서·값 계약뿐), **미확인**(환경이 없어 검증하지 못함)으로 표시한다. **Zadara zCompute 단일 노드 K3s 배포는 실제 검증했다**(helm install, `/readyz` database:true, E2E 20/20 — [cloud/zadara.md](cloud/zadara.md)). 다른 provider(AWS/GCP)는 미검증 템플릿이다.

## 1. 구성도 (provider 무관)

```
브라우저 ──► Ingress (Traefik/nginx, 클러스터 내 L7) ──► arg-web (nginx, 8080)
                               └──► arg-api (FastAPI, 8000) ──► ARG PostgreSQL (arg-data, 5432, ClusterIP)
                                        │  └─ /metrics(내부 scrape), OTLP(선택)
                                        └──► kube-apiserver ──► 평가 Job (arg-eval) ──► arg-api (결과 업로드)
                                                                              └──► (선택) 모델 게이트웨이/관측 upstream (443)
```

- **L7 진입점은 클러스터 내 Ingress**다. 관리형 로드밸런서(ALB/API Gateway, Cloud LB 등)는 **필수가 아니다** — provider 종속을 피하기 위해 Ingress가 그 역할을 한다. 관리형 LB를 쓰고 싶으면 provider 가이드에서 Ingress와 연결한다(선택).
- 네임스페이스: `arg-app` 또는 릴리스 네임스페이스(API·Web·마이그레이션·백업), `arg-data`(PostgreSQL), `arg-eval`(일회성 Job). 단일 노드에서는 릴리스 네임스페이스를 `arg-data`로 통일해 DB와 networkPolicy를 맞출 수 있다([cloud/zadara.md](cloud/zadara.md) 참고).
- DB 공급 방식은 두 가지다: **외부/인프라 소유 DB**(운영 기본, 차트는 DB를 만들지 않음) 또는 **차트의 로컬 opt-in PostgreSQL**(`localPostgres.enabled=true`, 로컬·단일 노드 개발·검증용).

### 배포 대상 (로컬이 기본)

같은 차트·이미지·배포 계약이 로컬과 클라우드에 동일하게 적용된다. **로컬이 1급 배포 대상(local-first)**이고 클라우드는 같은 절차를 각 환경에서 밟는 것이다:

| 대상 | 클러스터 | DB | 검증 |
|---|---|---|---|
| 로컬 (k3d/kind/OrbStack) | 개발자 소유 단일 노드 | localPostgres(ephemeral) | ✅ helm install → E2E 20/20 ([local.md](local.md)) |
| Zadara zCompute | IaaS 노드 + K3s | DB 전용 VM(관리형 PostgreSQL 없음) | ✅ helm install → E2E 20/20 ([cloud/zadara.md](cloud/zadara.md)) |
| AWS / GCP | EC2/GCE+K3s 또는 EKS/GKE | 관리형 DB(RDS/Cloud SQL) | 📝 미검증 템플릿 |

대상별 차이(클러스터 준비, 이미지 로드, 네트워크, 레지스트리)는 [providers/](cloud/README.md)에서 다룬다.

## 2. 배포 단위 — Helm 차트 `deploy/helm/arg` (렌더링 시험 + 실 클러스터 설치 검증)
| 항목 | 내용 | 근거 |
|---|---|---|
| 이미지 | api / web / eval-runner. **digest 가 없으면 렌더링 실패**(로컬·단일노드 `allowTag` 예외). 레지스트리는 provider 선택 | `tests/test_helm_chart.py` |
| 보안 | 비루트(uid 10001), seccomp RuntimeDefault, 읽기 전용 루트, capabilities drop ALL, 리소스 requests/limits | 위 시험 |
| 마이그레이션 | `alembic upgrade head` 를 Helm pre-install/pre-upgrade hook Job 으로 실행, API 시작 시 자동 실행 없음 | 위 시험 |
| 평가 Job RBAC | `arg-eval` 네임스페이스의 `batch/jobs` create/get/list/delete 만. ClusterRole 없음, Job SA 토큰 미마운트 | 위 시험 |
| 네트워크 | 기본 거부 + API→DB 5432, DNS, kube-apiserver(IP 지정 시), 선택 upstream 443(사설 대역 제외). Job 네임스페이스는 DB 로 나갈 수 없음 | 위 시험(렌더링). 실제 차단은 CNI 의존 — K3s(flannel) 단일 노드에서 설치 확인 |
| 노출 | Ingress(Traefik/nginx), `/metrics` 경로는 만들지 않음 | 위 시험 |
| 모니터링 | `/metrics` 내부 scrape, ServiceMonitor 는 CRD 가 있을 때만 | 렌더링 |
| 값 | `values.yaml`(기본, 중립), `deploy/providers/local/values.yaml`, `deploy/providers/zadara/values.yaml`. 새 provider 는 `deploy/providers/<provider>/values.yaml` + `README.md` 를 추가([providers](../deploy/providers/README.md)) | `helm lint`, `helm template`, 로컬 k3d + Zadara K3s 설치 |

**검증 상태:** **로컬 k3d 단일 노드**와 **Zadara 단일 노드 K3s** 양쪽에서 `helm install` → migrate hook → API/Web Running → `/readyz` database:true → E2E 20/20 확인(구현됨). 관리형 K8s(EKS/GKE)·멀티 노드·HA는 미검증.

## 3. 데이터베이스 (provider 무관 설계)
- **연결 문자열**: 인프라 Secret 의 URL 은 `postgresql://` 형식일 수 있다. `arg.db.session.normalize_url` 이 드라이버 접두사를 변환한다(`tests/test_db_url.py`). 이전 버그(`postgresql+psycopg://` 만 수용)는 수정됨.
- **Secret 은 네임스페이스 경계를 넘지 못한다**: DB Secret 이 `arg-data` 에 있으면 API·마이그레이션·백업이 있는 네임스페이스에 `arg-db`(키 `url`)를 운영자가 공급해야 한다(값을 셸 기록·Git 에 남기지 않는 방식). 단일 노드에서 릴리스 네임스페이스를 `arg-data` 로 두면 이 복사가 불필요하다.
- **백업**: 차트의 CronJob(`pg_dump --format=custom`, 보관일)과 복구 리허설 Job. 스크립트를 PostgreSQL 17 에서 실행해 "백업 → 임시 DB 복원 → 9개 테이블 행 수 일치" 확인(구현됨). **한계**: 기본 백업 PVC 는 DB 와 같은 노드 디스크(`local-path`)라 노드 장애를 막지 못한다. 장애영역이 다른 백업 대상(S3 호환 객체 저장소 등)과 보관·암호화는 **provider/인프라 결정 사항**이다.
- **TLS**: 클라이언트 TLS 는 provider 환경에 따라 다르다. 설계: 비공개 네트워크·ClusterIP·NetworkPolicy 경계를 1단계, 서버 인증서 + `sslmode=verify-full` 을 2단계(**설계만**).
- **스토리지/암호화**: 볼륨 타입·암호화·키 custody 는 **provider별로 다르므로** 각 provider 가이드에서 다룬다(예: [cloud/zadara.md](cloud/zadara.md) 의 gp2/볼륨 주의). core 는 PVC 계약만 둔다.

## 4. 이미지·릴리스 (레지스트리 중립)
- 레지스트리 중립 원칙(digest 배포, `latest` 금지, 멀티아키 amd64+arm64, 토큰 안전)은 [runbook.md](runbook.md)에 정의. 레지스트리별 구체 절차는 provider 가이드(GHCR→[zadara.md](cloud/zadara.md), ECR→[aws.md](cloud/aws.md), Artifact Registry→[gcp.md](cloud/gcp.md)).
- CI 게시 워크플로 `.github/workflows/publish-images.yml`, `Makefile`: 태그(`v*`)·수동 실행에서 게시. 게시 전 `make release-gate`(시험·프론트 빌드·차트 lint·fixture `arg gate` 보고) 통과.
- **레지스트리 없는 경로**: push 권한이 없거나 egress 가 없는 환경은 로컬 빌드 이미지를 노드 containerd 에 직접 import(#38). 아키텍처 일치(#37)에 주의.
- **미확인/한계**: CI 워크플로의 GitHub 실행(#39, `write:packages` 부재), 멀티아키 매니페스트 push(#37), 품질 승인은 release-gate 에 미포함(합성 fixture 통과 ≠ 품질 승인). 이미지 취약점 스캔은 #5.

## 5. 관측 (provider 무관)
- 구현됨: `/metrics`, JSON 로그, OTLP trace(`deploy/monitoring/`). ARG 는 **표준 형식만** 낸다 — 수집·대시보드·알림은 인프라 소관이며 특정 제품에 종속되지 않는다(교체 가능).
- **미확인**: 실제 collector 수집, 알림 수신자.

## 6. 남은 인프라 작업
| 작업 | 담당 | 비고 |
|---|---|---|
| 릴리스/`arg-data` 네임스페이스와 `arg-db`·`arg-api-tokens`·Job 토큰 Secret 생성 절차 | 인프라 | 값은 Git·문서 밖 |
| K8s NetworkPolicy 동작 확인, `dbPodLabels`·`kubeApiCidr` 실제 값 | 인프라 | 차트 값에 확인 필요로 표시. 단일 노드 K3s 는 확인됨 |
| 외부 장애영역 백업 대상, 보관·암호화, 복구 리허설 | 인프라 | 차트는 PVC 백업까지 |
| DB TLS | 인프라 | 2단계 |
| ARG 이미지 레지스트리 게시·digest 기록, 스캔·서명 | 인프라+개발 | #5, #37, #39 |
| 각 provider 실 배포 검증 | 인프라+개발 | Zadara ✅ 완료. AWS/GCP 는 템플릿(#36, #34) |
| 재배포 자동화 | 개발 | #41 |
| OIDC | 개발 | 현재 토큰 해시 파일 |
