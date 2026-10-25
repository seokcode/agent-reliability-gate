# ARG PostgreSQL access

이 문서는 현재 Zadara 개발 DB 접속 절차입니다. **2026-10-25 확인 기준** PostgreSQL 17.11, database `arg`, login role `arg_app`, 30 GiB PVC가 배포되어 `SELECT 1` 연결을 확인했습니다. ARG 제품 schema/migrations는 아직 없습니다.

## 주소와 보안 경계

| 위치 | 주소 |
|---|---|
| Kubernetes 내부 | `arg-postgres.arg-data.svc.cluster.local:5432` |
| 로컬 port-forward | `127.0.0.1:25432` |

PostgreSQL은 ClusterIP이며 외부에 5432를 공개하지 않습니다. Kubernetes 인증과 DB 비밀번호는 비밀정보입니다. 실제 `DATABASE_URL`은 인가된 운영자 장비의 `.arg/zadara/developer-db.env`에 mode `0600`으로 보관하고, 승인된 내부 인프라 시트의 `접속 정보` 탭에도 기록했습니다. 시트 ACL의 직접 공유 대상은 사용자가 모두 승인했습니다. **비밀값을 Git, 공개 문서, 채팅, shell history, 명령행 인자에 복사하지 않습니다.** 현재 외부 Secret Manager 연동은 없습니다.

현재 PostgreSQL client TLS는 구성되지 않았습니다(`sslmode=disable`). 로컬 연결은 Bastion SSH 및 Kubernetes API port-forward 터널 안에서만 전달됩니다. 이 구성은 DB native TLS 설정과 동일하지 않습니다.

## 개발자 장비에서 접속

필요 항목: [서버 접속 가이드](server-access.md)의 SSH 터널이 실행 중이어야 하며, `kubectl`과 `psql` client가 필요합니다. 현 운영자 Mac에는 `psql`이 설치되어 있지 않아 로컬 client 인증은 아직 확인되지 않았습니다. DB 연결 자체는 클러스터 내부에서 검증됐습니다.

### 1. DB port-forward 시작

새 터미널에서 실행하고 연결하는 동안 이 터미널을 유지합니다.

```sh
kubectl --kubeconfig .arg/zadara/managed-kubeconfig \
  -n arg-data port-forward --address 127.0.0.1 \
  svc/arg-postgres 25432:5432
```

### 2. 로컬 전용 비밀정보로 접속

다른 터미널에서 private env file을 읽습니다. 파일 내용이나 비밀번호는 출력하지 않습니다.

```sh
set -a
source .arg/zadara/developer-db.env
set +a

psql "$DATABASE_URL"
```

연결 확인용 read-only SQL:

```sql
SELECT current_database(), current_user, version();
```

끝나면 `psql`, port-forward, SSH tunnel을 종료합니다. 셸에 `set -x`를 켜지 않습니다.

## ARG Pod에서 접속

ARG workload가 배포될 때는 namespace-scoped Secret에서 `DATABASE_URL`을 주입하고, 앱은 다음 service 주소를 사용하도록 구성합니다. 아래 URL에는 비밀번호가 포함되어 있지 않습니다.

```text
postgresql://arg_app@arg-postgres.arg-data.svc.cluster.local:5432/arg?sslmode=disable
```

Secret 이름은 `arg-data/arg-db-credentials`이며 K3s Secret encryption이 활성화되어 있습니다. 제품 Pod는 필요한 namespace/network policy에서만 DB에 접근하도록 제한해야 합니다. Secret 값을 출력하는 `kubectl get secret -o yaml` 명령은 실행하거나 로그에 남기지 않습니다.

## 비밀정보 전달 및 회수

- 현재 운영자 장비의 파일은 `.arg/zadara/developer-db.env`; Git ignore 및 mode `0600`입니다.
- 다른 개발자는 이 파일에 자동 접근할 수 없습니다. 시트에 접근 권한이 부여된 사용자는 `접속 정보` 탭의 credential section에서 DB URL을 확인할 수 있습니다.
- DB 계정/비밀번호를 공개 저장소, 공개 Google Drive 문서, issue/PR, shell command history에 복사하지 않습니다.
- Bastion private key는 승인된 내부 Drive 폴더에 공유됩니다. K3s token과 kubeconfig는 계속 로컬에만 보관합니다.

## 운영상 미완료 항목

- 단일 PostgreSQL 인스턴스와 단일 K3s node이며 HA가 아닙니다.
- 자동화된 외부 백업 target, retention, 복구 rehearsal가 없습니다. 데이터 디스크만을 백업으로 간주하면 안 됩니다.
- PostgreSQL TLS와 외부 Secret Manager 연동은 구성되지 않았습니다.
- Zadara volume encryption 메타데이터가 API별로 상충하며 provider key custody/customer-managed key는 확인되지 않았습니다.
- 이미지 점검에서 High 취약점 3건이 기록되어 재검사와 해결 판단이 필요합니다.

따라서 현재는 제한된 개발/검증용 DB 접속 경로이며 production-ready DB 운영을 의미하지 않습니다.

## 관련 자료

- [서버 접속 가이드](server-access.md)
- 내부 주소 및 작업 상태: Google Sheet **인프라 현황 → 접속 정보** 탭.
- [Zadara Volume Types](https://guides.zadarastorage.com/cs-admin-guide/latest/msp-storage-management-volume-types.html)
- [K3s Secret encryption](https://docs.k3s.io/security/secrets-encryption)
