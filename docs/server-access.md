# ARG server access

이 문서는 ARG Zadara 개발 인프라와 개발자 로컬 Kubernetes의 접속 경로를 설명합니다. **2026-10-25 확인 기준** Zadara에는 Bastion, 단일 노드 K3s, ARG PostgreSQL이 있습니다. ARG Web/API와 제품 배포물은 아직 없으므로 서버 접근 성공을 제품 E2E 완료로 해석하면 안 됩니다.

## 실제 접속 값

Zadara 주소, 허용된 운영자 IP, 인스턴스 상태는 내부 Google Sheet **인프라 현황 → 접속 정보** 탭을 기준으로 확인합니다. 공개 저장소와 이 문서에는 live IP와 비밀값을 복제하지 않습니다.

Bastion 접속 키는 승인된 내부 Drive 폴더에서 공유하며, 내려받은 사본은 인가된 운영자 장비의 `.arg/zadara/` 아래에 권한 `0600`으로 보관합니다. K3s 접근 키, `managed-kubeconfig`, K3s token은 장비 밖으로 복사하지 않습니다. 모든 키와 비밀값은 Git 및 공개 문서에 넣지 않습니다.

## Zadara Bastion 및 K3s 접속

필요 항목: 승인된 운영자 네트워크(`/32` 허용), SSH, `kubectl`, 그리고 `.arg/zadara/`의 Bastion private key, `bastion_known_hosts`, `managed-kubeconfig`. Bastion 로그인은 `ubuntu` 사용자와 SSH key 인증을 사용합니다. password 방식의 별도 `barrelzebra2149` 계정은 현재 구성되어 있지 않습니다.

### 1. SSH 터널 시작

Sheet의 Bastion public IP와 K3s node private IP를 아래 변수에 넣습니다. Bastion SSH는 TCP 443으로, K3s API는 Bastion을 거친 private TCP 6443으로만 접근합니다.

```sh
BASTION_HOST="<접속 정보 탭의 Bastion public IP>"
K3S_NODE_PRIVATE_IP="<접속 정보 탭의 K3s private IP>"

ssh -p 443 \
  -i .arg/zadara/arg-bastion-operator-20261025 \
  -o IdentitiesOnly=yes \
  -o UserKnownHostsFile=.arg/zadara/bastion_known_hosts \
  -o StrictHostKeyChecking=yes \
  -N -L "16443:${K3S_NODE_PRIVATE_IP}:6443" \
  "ubuntu@${BASTION_HOST}"
```

SSH 터널을 연 터미널은 그대로 둡니다. Bastion은 허용된 운영자 `/32`에서만 접속할 수 있습니다. K3s node의 public 주소에 직접 SSH하지 않습니다.

### 2. Kubernetes 확인

다른 터미널에서 실행합니다. 제공된 kubeconfig API endpoint는 로컬 터널 `127.0.0.1:16443`을 가리킵니다.

```sh
kubectl --kubeconfig .arg/zadara/managed-kubeconfig get nodes -o wide
kubectl --kubeconfig .arg/zadara/managed-kubeconfig get pods -A
```

터널이 닫히면 Kubernetes API 접근도 끝납니다. kubeconfig에는 클러스터 인증 자료가 포함되므로 로컬에서만 사용하고, Git/Drive/Sheet에 복사하지 않습니다.

## 개발자 로컬 Kubernetes

로컬 클러스터는 개발자 장비에서 설치·관리합니다. 이미 검증된 개발 환경은 OrbStack 지원 서비스 smoke test이며, 이것은 ARG Web/API 제품 E2E 검증이 아닙니다.

```sh
kubectl config get-contexts
kubectl config current-context
```

작업 전에 의도한 로컬 context인지 직접 확인하고, Zadara kubeconfig와 로컬 context를 혼용하지 않습니다. ARG 애플리케이션 image/chart가 아직 없으므로 제품을 로컬에 원클릭 배포하는 절차는 구현 전입니다.

## 접근 통제와 현재 경계

- 운영자 → Bastion: SSH TCP 443, 승인된 운영자 `/32`만 허용.
- Bastion → K3s node: TCP 22 및 6443, node private IP로 제한.
- K3s API → 운영자 장비: SSH local tunnel로 전달.
- PostgreSQL: ClusterIP 전용, 외부 TCP 5432 비공개. 개발자 접근은 [DB 접속 가이드](database-access.md)를 따릅니다.
- Zadara는 단일 K3s node이므로 node 장애 시 HA가 없습니다. 백업·복구 rehearsal도 완료되지 않았습니다.

## 문제 해결

| 증상 | 확인 |
|---|---|
| SSH timeout/refused | 현재 운영자 public IP가 허용된 `/32`인지, Bastion public IP와 TCP 443을 Sheet에서 확인합니다. |
| host key 경고 | 경고를 무시하거나 `StrictHostKeyChecking`을 끄지 않습니다. 운영자에게 최신 `bastion_known_hosts`를 승인된 방식으로 받습니다. |
| `kubectl` 연결 실패 | SSH 터널이 살아 있는지, kubeconfig의 API endpoint가 `127.0.0.1:16443`인지 확인합니다. |
| 인증 실패 | private key/kubeconfig를 공개 채널로 보내지 말고 인가된 운영자에게 재발급·회수 상태를 확인합니다. |

## 관련 자료

- 내부 접속 주소와 작업 상태: Google Sheet **인프라 현황 → 접속 정보** 탭.
- [DB 접속 가이드](database-access.md)
- [GHCR 이미지 게시 가이드](ghcr-publishing.md)
