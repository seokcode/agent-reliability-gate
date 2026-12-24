# 배포 개요 — 어디에, 어떻게 올릴까 (#112)

ARG 는 같은 Helm 차트로 **로컬**과 **클라우드**에 올라가며, 저장소(DB)와 관측(모니터링)은 **번들**을 쓰거나 **기존 것**에 붙일 수 있습니다. 아래 3가지 중 상황에 맞는 걸 고르세요.

| 시나리오 | 서버 | DB | 모니터링 | 한 줄 |
|---|---|---|---|---|
| **A. 로컬에 전부** | 로컬 k3d/k8s | 번들 PostgreSQL | 번들 Prometheus | 노트북에서 전부 자급자족으로 띄워 체험 |
| **B. 클라우드** | 클라우드 k8s | **번들 PostgreSQL**(빠른 시작) 또는 **관리형 PostgreSQL**(운영) | 번들 Prometheus | 빠른 시작은 번들 DB, 운영은 외부 관리형 DB |
| **C. 기존 인프라에 붙이기** | 로컬/클라우드 | **기존 DB** | **기존 Datadog/Grafana/Prometheus** | 이미 쓰는 저장소·관측에 ARG 를 연결 |

세 경우 모두 **배포하면 관리자 계정이 자동 생성**됩니다(아이디 `admin`, 랜덤 비번). 비번 확인·첫 로그인은 [getting-started.md](getting-started.md#2-첫-로그인-부트스트랩-관리자).

---

## A. 로컬에 전부

번들 DB·관측까지 한 번에. 가장 빠른 체험 경로입니다.

```sh
# 로컬 클러스터(k3d 등) + 이미지 로드 + helm 설치. 상세:
```
→ [docs/local.md](local.md) 를 따릅니다. 핵심 값:

```yaml
localPostgres.enabled: true          # 번들 PostgreSQL(StatefulSet+PVC)
observability.prometheus.enabled: true  # 번들 Prometheus(관측 탭이 이걸 질의)
api.insecureCookies: true            # HTTP 로컬 전용(운영 금지)
```

- 설치 후 비번: `kubectl -n <ns> logs job/<release>-bootstrap-admin` (로컬은 `bootstrapAdmin.revealPassword=console` 권장) 또는 Secret.
- 데이터 넣기: `python scripts/demo_seed.py` 로 실제 평가 흐름을 태워 비교·결정·검토 큐까지 채웁니다.

## B. 클라우드

같은 차트를 클라우드 k8s 에 올립니다.

**빠른 시작(번들 DB):** 서버 1대에 올리는 전체 명령은 [cloud/quickstart.md](cloud/quickstart.md) 에 있습니다. 번들 PostgreSQL 이 클러스터 안에 뜹니다. 단일 노드(K3s 등)에서는 동작하지만, 노드·디스크 장애에 데이터가 같이 사라지므로 체험·검증용입니다.

**운영(외부 DB):** 멀티 노드·HA 운영에서는 외부 관리형 DB 를 권장합니다. 관리형 PostgreSQL(AWS RDS, GCP Cloud SQL 등)을 최소 사양으로 만들고 Secret 에 연결 문자열을 넣습니다(절차: [external-db.md](external-db.md)). 관리형이 없는 IaaS(예: Zadara zCompute)는 같은 VPC 의 DB 전용 VM 을 씁니다([cloud/zadara.md](cloud/zadara.md) 6절).

- 관측: 번들 Prometheus 를 쓰거나 C 처럼 기존 것에 붙입니다.

```yaml
localPostgres.enabled: false
api.secrets.databaseUrl: { name: arg-db-external, key: url }   # 운영자가 만드는 Secret
backup.databaseUrlSecret: { name: arg-db-external, key: url }
observability.prometheus.enabled: true
ingress.enabled: true
ingress.host: <your-host>            # 예: arg.example.com 또는 <ip>.nip.io
api.publicOrigin: https://<your-host>
```

→ provider 별 상세: [docs/cloud/README.md](cloud/README.md) (AWS / GCP / Zadara).
- 비번은 기본 `revealPassword=secret`: `kubectl -n <ns> get secret <release>-admin-bootstrap -o jsonpath='{.data.password}' | base64 -d`.
- 데이터는 CI(GitHub Actions)가 평가 결과를 API 로 업로드하는 경로로 들어옵니다(웹은 리뷰·승인 콘솔).

## C. 기존 인프라에 붙이기

이미 운영 중인 저장소·관측에 ARG 를 연결합니다. 번들을 끄고 기존 것을 가리킵니다.

**기존 DB (빈 DB 든 운영 DB 든):**
```yaml
localPostgres.enabled: false         # 번들 PostgreSQL 끔
# Secret arg-db(키 url)에 기존 DB 연결 문자열을 둔다
```
- 스키마 구성·확인은 `arg db upgrade` / `arg db check` / `arg db current` CLI 로. 빈 DB 에 대고 돌리면 전체 마이그레이션이 적용됩니다.
- 상세·주의(웹에서 접속정보 입력하지 않음, 백업 먼저): [docs/external-db.md](external-db.md)

**기존 모니터링 (Datadog / Grafana / Prometheus / Tempo 등):**
```yaml
observability.prometheus.enabled: false              # 번들 Prometheus 끔
observability.prometheus.externalUrl: http://<기존-prometheus>:9090  # 웹 '관측' 탭이 기존 Prometheus 를 질의
api.otlpEndpoint: http://<기존-OTLP-수집기>            # 트레이스를 기존 백엔드로(Datadog/Tempo/Jaeger)
```
- ARG 는 `/metrics`(Prometheus 포맷)와 OTLP(트레이스)를 **표준으로** 내보내므로 벤더 중립입니다. 기존 Prometheus/Datadog Agent 가 `/metrics` 를 scrape 하면 됩니다.
- `externalUrl` 이 비어 있고 번들도 꺼져 있으면 웹 관측 탭은 "미구성"으로 표시됩니다.
- 상세·서비스별 요령: [docs/monitoring.md](monitoring.md)

---

## 공통: HTTPS (어느 클라우드든)

ARG 차트는 인증서를 **만들지 않는다**(클러스터마다 도메인·인증서 공급자가 달라서다). 대신 표준 부품 두 개가 있으면 **값 몇 줄로 자동 발급·갱신**된다.

| 준비물 | 내용 |
|---|---|
| 도메인 | ARG 를 가리키는 호스트 이름(예: `arg.example.com`). 없으면 `<공인IP>.nip.io` 같은 와일드카드 DNS 도 된다(공유 도메인이라 발급 한도가 공유될 수 있다) |
| cert-manager | 클러스터에 1회 설치 + Let's Encrypt `ClusterIssuer`(HTTP-01 이면 80 포트가 인터넷에 열려 있어야 함, DNS-01 이면 DNS API 토큰) |

```yaml
ingress:
  enabled: true
  className: <traefik|nginx|...>
  host: arg.example.com
  tlsSecretName: arg-tls                          # cert-manager 가 이 Secret 에 인증서를 넣는다
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt-prod
api:
  publicOrigin: https://arg.example.com
  insecureCookies: false                          # 기본값. Secure·__Host- 쿠키
  trustedProxies: <Ingress 컨트롤러 파드 IP/CIDR> # 로그인 잠금이 실제 사용자 IP 로 동작하게(비우면 전원이 한 IP 로 보인다)
networkPolicy:
  ingressNamespace: <Ingress 컨트롤러 네임스페이스>
  allowAcmeHttp01: true                           # HTTP-01 + NetworkPolicy 일 때 검증 파드 허용
```

- **웹 이미지는 어느 주소에서나 그대로 쓴다**: 기본값(`VITE_ARG_API_URL=/`)은 웹과 같은 주소의 API 를 부른다. API 를 다른 주소에 둘 때만 그 주소로 이미지를 따로 빌드한다.
- `trustedProxies` 는 **그 대역 안의 모든 파드가 `X-Forwarded-For` 를 위조할 수 있다**는 뜻이다. 가능하면 Ingress 컨트롤러 IP 만 준다. hostNetwork Ingress 나 앞단 클라우드 LB 가 있으면 믿을 대상은 노드 IP·LB IP 다.
- 웹 이미지(nginx)는 CSP·X-Frame-Options·nosniff 등 보안 헤더를 기본으로 보낸다. CSP `connect-src` 에는 `VITE_ARG_API_URL` 의 origin 이 빌드 때 자동으로 들어간다. HSTS·HTTP→HTTPS 리다이렉트는 TLS 를 끝내는 Ingress 에서 건다(Traefik 예: [providers/zadara/tls/](../deploy/providers/zadara/tls/)).
- Ingress 컨트롤러가 실제 클라이언트 IP 를 받는지 확인한다. 클라우드 LB·`externalTrafficPolicy=Cluster` 는 출발지를 바꿀 수 있다(K3s 예: [traefik-client-ip.yaml](../deploy/providers/zadara/traefik-client-ip.yaml)).
- 실제 적용 기록과 함정: [cloud/zadara.md](cloud/zadara.md) 8절.

## 공통: 전부 번들 vs 기존 것 전환 요약

| 구성요소 | 번들로 쓰기 | 기존 것에 붙이기 |
|---|---|---|
| DB | `localPostgres.enabled=true`(기본값, 단일 노드) | `localPostgres.enabled=false` + 운영자 Secret(예: `arg-db-external`) |
| 지표(Prometheus) | `observability.prometheus.enabled=true` | `=false` + `observability.prometheus.externalUrl=<기존>` |
| 트레이스 | (수집기 없으면 꺼짐) | `api.otlpEndpoint=<기존 OTLP>` |
| 관리자 | 자동 생성(아이디 `admin`) | 동일 — 또는 `bootstrapAdmin.enabled=false` 후 `arg user create-admin` |

## 이미지 플랫폼 (arm64 / amd64)

- **로컬 개발**: Mac(arm64)에서 네이티브로 빌드하는 게 빠릅니다.
- **배포**: 노드 아키텍처에 맞춰야 합니다. amd64 노드(대부분의 클라우드)에는 `--platform linux/amd64` 로 빌드·로드합니다. 플랫폼이 어긋나면 CRI 가 조용히 무시하고 레지스트리 pull 로 폴백할 수 있습니다(디버깅 어려움).
- **레지스트리 없는 단일 노드 import**(현재 Zadara 경로): 노드 arch 에 맞춘 단일 플랫폼으로 빌드→전송→import 합니다.
  ```sh
  docker buildx build --platform linux/amd64 -f deploy/docker/Dockerfile --target api -t arg-api:<tag> --load .
  docker save arg-api:<tag> | gzip > arg-api.tar.gz        # 노드로 scp
  sudo k3s ctr -n k8s.io images import --platform linux/amd64 arg-api.tar.gz
  ```
  import 후 노드의 임시 tar 는 즉시 지웁니다(디스크 압박 방지).
- 레지스트리 게시 경로(GHCR 등)는 `docker buildx` multi-arch manifest(amd64+arm64)로 push 합니다(게시 워크플로, 현재 미사용).

## 더 보기
- 설치 후 첫 사용: [getting-started.md](getting-started.md)
- 운영 레퍼런스(백업·장애·관측): [runbook.md](runbook.md)
- 인프라 설계·한계: [infra-design.md](infra-design.md)
