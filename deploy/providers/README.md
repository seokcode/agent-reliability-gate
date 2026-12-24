# 클라우드별 배포 값 (providers)

차트는 하나(`deploy/helm/arg`, 클라우드 중립)이고, 클라우드마다 다른 것은 이 폴더의 `values.yaml` 과 안내에만 둡니다. 새 클라우드를 추가할 때는 폴더를 하나 만들고 `values.yaml` + `README.md` 를 둡니다.

| 폴더 | 상태 | DB | 이미지 | 상세 가이드 |
|---|---|---|---|---|
| [local/](local/) | ✅ 검증 | 번들 PostgreSQL(체험 전용) | 로컬 빌드 태그 | [docs/local.md](../../docs/local.md) |
| [k3s/](k3s/) | ✅ 검증(새 K3s 단일 노드) | 번들 PostgreSQL(체험·검증용) | 게시된 릴리스 태그 | [docs/cloud/quickstart.md](../../docs/cloud/quickstart.md) |
| [zadara/](zadara/) | ✅ 검증(단일 노드) | **DB 전용 VM**(관리형 PostgreSQL 없음) | 노드에 직접 import([registryless](../registryless/)) | [docs/cloud/zadara.md](../../docs/cloud/zadara.md) |
| [aws/](aws/) | 📝 템플릿 | 관리형 RDS for PostgreSQL | ECR digest | [docs/cloud/aws.md](../../docs/cloud/aws.md) |
| [gcp/](gcp/) | 📝 템플릿 | 관리형 Cloud SQL for PostgreSQL | Artifact Registry digest | [docs/cloud/gcp.md](../../docs/cloud/gcp.md) |

## 원칙

- **클라우드에서는 DB 를 클러스터 안에 두지 않는다.** 관리형 PostgreSQL 을 최소 사양으로 쓰고, 관리형이 없으면 같은 VPC 의 DB 전용 VM 을 쓴다. 번들 PostgreSQL(`localPostgres`)은 노드 하나에 데이터가 묶이므로 `local/` 과 서버 1대 빠른 설치 `k3s/` 에서만 켠다.
- DB 연결 문자열은 운영자가 만드는 Secret `arg-db-external`(키 `url`)에 둔다. 차트가 소유한 `arg-db` 와 이름을 달리해, 번들 DB 를 끌 때 helm 이 Secret 을 지우지 않게 한다.
- 실제 주소·IP·digest·비밀값은 이 폴더에 쓰지 않는다. 설치 시 `--set` 이나 git 밖 values 파일로 넣는다.

## 설치 형태 (공통)

```sh
helm upgrade --install arg deploy/helm/arg -n <ns> \
  -f deploy/providers/<cloud>/values.yaml \
  [-f ~/.arg/<cloud>/values.private.yaml] [--set ...]
```
