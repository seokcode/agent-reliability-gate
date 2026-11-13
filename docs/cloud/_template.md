# <Provider 이름> 배포 가이드

> **상태: 📝 템플릿 (미검증).** 이 클라우드에서 아직 실제 배포·검증을 하지 않았다. 아래 항목을 실제로 밟아 확인한 뒤 상태를 '✅ 검증 완료'로 바꾸고, 검증하지 못한 단계는 명시한다.

공통 절차(이미지 준비 → Secret → helm → 검증)는 [core 런북](../runbook.md)을 따른다. 이 문서는 **<Provider>에서만 다른 점**만 적는다. 공통 절차를 복제하지 않는다.

## 1. 노드 생성
- 인스턴스 생성 방식(콘솔/CLI/IaC), 권장 최소 타입(2 vCPU / 4 GiB 이상), AMI/이미지.
- SSH 키 관리 방식.

## 2. 네트워크 / 방화벽
- 노드 접근 경로(직접 공인 IP / bastion / VPN).
- 방화벽·보안그룹 인바운드(관리 포트는 최소 권한), egress 제약.
- egress 인터넷·DNS가 되는지(이미지 pull / K3s 설치에 필요).

## 3. L7 진입점
- **클러스터 내 Ingress(Traefik/nginx)를 기본으로 한다.** 관리형 LB(ALB 등)를 쓸지, 쓴다면 어떻게 Ingress와 연결하는지.

## 4. 레지스트리 / 이미지
- 이미지 레지스트리(해당 클라우드 레지스트리 또는 GHCR). 레지스트리 없이 가면 노드 containerd import.
- **노드 arch에 맞는 플랫폼으로 빌드**(멀티아키 정책 #37).

## 5. 저장소 / 디스크
- 루트 디스크 크기 확인, 필요 시 추가 볼륨을 `/var/lib/rancher`에.

## 6. 배포 / 검증
- `helm install -f deploy/providers/<provider>/values.yaml ...`
- `/readyz`(database:true), `scripts/e2e.py` 20/20.

## 특이사항 / 함정
- 이 클라우드에서만 겪은 문제와 해결을 기록한다(다음 사람을 위해).
