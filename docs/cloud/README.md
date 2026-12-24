# 배포 대상 가이드 (로컬 + 멀티클라우드)

ARG는 **로컬 우선·멀티클라우드 중립**을 목표로 한다(#34). 배포의 공통 절차는 대상 환경과 무관하며, 여기 `providers/` 아래 문서는 각 대상에서 **다른 점만** 설명한다. 공통 절차를 통째로 복제하지 않는다(문서 drift 방지).

**로컬이 기본(local-first)이다.** 클라우드 provider는 로컬에서 검증한 것과 같은 core 절차를 각 환경에서 밟는 것이다.

## 공통 전제 (어느 대상이든 동일)

ARG 배포는 특정 관리형 서비스에 의존하지 않는다. 다음 재료만 있으면 로컬이든 클라우드든 동일하게 뜬다:

1. **Kubernetes** — 로컬은 k3d/kind/OrbStack, 클라우드 단일 노드는 K3s 권장(경량). 관리형 K8s(EKS/GKE 등)도 가능
2. **컨테이너 이미지** — ARG api/web/eval. 레지스트리 pull 또는 클러스터/노드에 직접 로드. 노드 arch에 맞춘 플랫폼(#37)
3. **Helm** — `deploy/helm/arg` 차트로 설치. 대상별 값은 [`deploy/providers/<대상>/values.yaml`](../../deploy/providers/README.md)
4. **L7 진입점** — **클러스터 내 Ingress(Traefik/nginx)**. 관리형 로드밸런서(ALB/API Gateway 등)는 **필수가 아니다** — Ingress가 그 역할을 하므로 벤더 종속을 피한다
5. **PostgreSQL(클러스터 밖)** — 클라우드는 관리형 PostgreSQL(RDS, Cloud SQL 등)을 최소 사양으로 쓰고, 관리형이 없으면(예: Zadara) 같은 VPC 의 DB 전용 VM 을 쓴다. 차트의 번들 PostgreSQL 은 로컬·서버 1대 체험용이다

핵심 절차(이미지 준비 → Secret → `helm install` → `/readyz`·E2E 검증)는 [core 런북](../runbook.md)을 따른다. 아래 표에서 대상을 고르고, 그 문서의 "다른 점"만 적용한다.

## 배포 대상별 상태

| 대상 | 문서 | 상태 |
|---|---|---|
| **로컬 Kubernetes** (k3d/kind/OrbStack) | [local.md](../local.md) | ✅ 검증 완료 — **기본 배포 대상** |
| **서버 1대(K3s)** — 어느 클라우드든 | [quickstart.md](quickstart.md) | ✅ 새 K3s 에서 설치·로그인 확인(공인 인증서 발급은 Zadara 에서 확인) |
| Zadara zCompute | [zadara.md](zadara.md) | ✅ 실제 배포·E2E 검증 완료 (첫 클라우드) |
| AWS | [aws.md](aws.md) | 📝 템플릿 (미검증) |
| GCP | [gcp.md](gcp.md) | 📝 템플릿 (미검증) |
| 그 외 | [_template.md](_template.md) | 신규 대상 추가용 빈 템플릿 |

> 코드를 몰라도 되는 **체험**(단일 컨테이너 데모, 배포 아님)은 [demo.md](../demo.md)를 보라.

## 새 대상(provider) 추가

[_template.md](_template.md)를 복사해 `providers/<name>.md`로 만들고, 그 환경에서만 다른 항목(클러스터 준비, 네트워크/방화벽, 레지스트리, L7 진입점, egress 특이사항)만 채운다. 공통 절차는 core 런북을 링크로 참조한다.

## 보안 원칙 (전 대상 공통)

- live IP·키·토큰·kubeconfig 같은 **비밀값은 레포에 넣지 않는다**. 로컬 `.arg/<provider>/`(0600) 또는 승인된 내부 채널에만 둔다.
- 방화벽/보안그룹은 **최소 권한**. 관리 포트(SSH, kube-apiserver)는 bastion/허용 IP로 제한한다.
