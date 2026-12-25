# 이미지 게시·취약점 스캔·서명과 digest 배포 (#354)

## 1. 게시
`publish-images.yml`(수동 실행 또는 `v*.*.*` 태그)이 순서대로 실행한다.
1. **release-gate**(GitHub-hosted + PostgreSQL 17 서비스): `make release-gate`. pytest 전체, 프런트엔드 시험·빌드, `helm lint`, 고정 fixture의 의도된 회귀를 게이트가 잡는지 확인
2. **publish**(이미지마다 1개): `linux/amd64` 빌드 → GHCR push → 게시한 digest를 다시 받아 Trivy로 스캔(`HIGH,CRITICAL`, 수정 가능한 것만, 하나라도 있으면 실패) → cosign keyless 서명 → SBOM(SPDX) 생성과 attestation
3. **deploy**: `vars.ARG_DEPLOY_ENABLED == 'true'`일 때만 돈다. 이 저장소는 꺼져 있다(아래 4절 방식으로 배포)

이미지: `arg-api`, `arg-eval-runner`, `arg-web`, `arg-pg-client`(백업·복구 Job용 pg_dump 클라이언트)

## 2. 2026-12-10 게시 결과(run 48561460868, main `499de01`)
| 이미지 | digest | Trivy HIGH+CRITICAL |
|---|---|---|
| arg-api | `sha256:c704d56f6ebb1d33a9d43dca08e8c931f367a553cb04d95745cc8f9c4d59170e` | 0 |
| arg-eval-runner | `sha256:fe6580965964e72063caa925df2f9beab6fcbe57965e7dfcdd6936a5a2380e01` | 0 |
| arg-web | `sha256:d83a4d385eb292e5b08cd2b5152aa4633f06c5c0690df3e66fa696400334286a` | 0 |
| arg-pg-client | `sha256:24cf270b14b67dac4e6b987beeb61d02f40209b3341a314b84ede969d44d78cf` | 0 |

예외 없음. Trivy 버전은 0.70.0이고 기준은 `--ignore-unfixed`다(수정판이 아직 없는 취약점은 세지 않는다).

### PostgreSQL 이미지 재검사
| 이미지 | HIGH | CRITICAL | 비고 |
|---|---|---|---|
| 지금까지 운영 백업에 쓰던 `postgres:17`(`sha256:58b1ad18…`, Debian 13.7) | 94 | 1 | Debian 패키지 69, `gosu`의 Go 표준 라이브러리 26 |
| 최신 공식 `postgres:17.11`(`sha256:ff871389…`) | 162 | 1 | 같은 원인 |
| `arg-pg-client`(위 17.11에 Debian 보안 업데이트 적용, `gosu` 제거, uid 999) | 0 | 0 | `deploy/docker/Dockerfile.pg-client` |

백업·복구 Job은 처음부터 uid 999로 `bash /scripts/*.sh`를 실행해서 entrypoint와 `gosu`를 쓰지 않는다. pg_dump 17.12 클라이언트는 서버 17.11과 메이저 버전이 같다. DB VM의 PostgreSQL 서버는 컨테이너가 아니라 Ubuntu 패키지(17.11)다.

## 3. 서명 검증
GHCR 패키지가 비공개인 동안에는 운영자 로컬 토큰에 `read:packages` 권한이 없으면 `cosign verify`가 DENIED된다. 그래서 검증은 Actions 안에서 한다.
```sh
gh workflow run verify-images.yml -f api=<digest> -f eval=<digest> -f web=<digest> [-f pg_client=<digest>] [-f export=true]
```
서명자를 `https://github.com/cloudbro4-arg/agent-reliability-gate/.github/workflows/publish-images.yml@refs/heads/main`(OIDC 발급자 `https://token.actions.githubusercontent.com`)로 제한하고, 서명과 SPDX attestation을 모두 확인한다. `read:packages` 권한이 있는 머신에서는 같은 명령을 직접 실행할 수 있다.
```sh
cosign verify ghcr.io/cloudbro4-arg/arg-api@<digest> \
  --certificate-identity https://github.com/cloudbro4-arg/agent-reliability-gate/.github/workflows/publish-images.yml@refs/heads/main \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```
2026-12-10: run 48563312681(앱 이미지 3개), run 48563548424(4개 + export) 모두 성공했다.

## 4. digest로 배포(레지스트리 자격 증명 없는 노드)
Zadara 노드에는 GHCR 자격 증명을 두지 않는다. 백업 CronJob과 평가 Job에도 pull secret이 없다. 서명 검증을 통과한 이미지만 노드에 넣는다.
1. `verify-images.yml`을 `export=true`로 실행한다. 검증한 digest만 `docker save`해 1일 보관 artifact로 올린다(`SHA256SUMS` 포함)
2. 내려받아 체크섬을 확인한다. OCI 아카이브의 index에 `io.containerd.image.name`을 `repo@<digest>`로 붙인다(내용과 digest는 바꾸지 않는다)
3. 노드에서 `k3s ctr -n k8s.io images import --platform linux/amd64` → `k3s crictl inspecti repo@<digest>`로 확인
4. `helm upgrade`에서 `image.allowTag=false`와 `image.{api,eval,web}.digest`, `backup.image.{repository,digest}`를 지정한다. kubelet은 "already present on machine"으로 로컬 이미지를 쓴다(pull 없음)

2026-12-10 결과: Helm rev 53. api·web·평가 Job(`ARG_EVAL_IMAGE`)·백업 Job이 모두 위 digest로 동작하고, 백업 성공, `/readyz` database:true, 공개 URL e2e 38/38.

## 5. 2026-12-22 배포(run 51049026437, main `56cd77d`, Helm rev 54)
| 이미지 | digest |
|---|---|
| arg-api | `sha256:72119244d8dc355780411c08c7624c6bb57a32e4b3beadbd80798e12b4c767b9` |
| arg-eval-runner | `sha256:73e39552d64f0301a577cfaff8a572b7c5eb857cad8cd4a200ecd15421bc688f` |
| arg-web | `sha256:9e7686a59b3adec2d62f62d201de97693a52d38ba460cc70e0c69e08e6f71872` |

- 3개 모두 Trivy 통과, 서명·SBOM 검증 성공(run 51050953970). 4절 절차로 반입했고 매니페스트 변경은 이미지 digest 뿐이다.
- `arg-pg-client` 는 Trivy 가 CVE-2026-150246(HIGH, `login.defs`, 수정판 `1:4.17.5-0+deb13u1`)으로 막아 게시 run 이 실패로 끝났다. 운영 백업은 2절의 12-10 digest 를 그대로 쓴다. 그 이미지의 `login.defs` 도 `1:4.17.4-2+deb13u1` 이라 같은 취약점 대상이다.
- 확인: 배포 직전 DB 백업 성공, 스키마 0022·drift 없음, `/readyz` DB·게이트웨이 정상, 웹 200, 비로그인 API 401. 공개 URL e2e 는 돌리지 않았다.

## 6. 2026-12-24 배포(run 51468437563, main `f05928e`, Helm rev 55)
| 이미지 | digest |
|---|---|
| arg-api | `sha256:afe635b2c2be9dec562c84dd75cb8177e00899afd9016d49f276ca98372655f9` |
| arg-eval-runner | `sha256:2019b487642841841cc32cfbdd4c7c9e71c25d3a35c02a69b458fde883dd6c4d` |
| arg-web | `sha256:048a98e6f1c61193c717fe78d92bee63a7335f19b152e2961d323d8f82f5ccbf` |
| arg-pg-client | `sha256:3703595aa0d7a25a2f65f1471adaeed7940d3a7aa637a7f19fcc8246e12ab696` |

- 4개 모두 Trivy 통과, 서명·SBOM 검증 성공(run 51470373201). `arg-pg-client` 는 캐시 없이 빌드해 5절의 CVE-2026-150246 이 해소됐고(#500), 운영 백업도 이 digest 로 바꿨다.
- 매니페스트 변경은 이미지 digest 4개뿐이다. 되돌릴 때는 rev 54.
- 확인: 배포 직전 백업 성공, 새 `arg-pg-client` 로 백업 Job 성공, 스키마 0022, `/readyz` DB·게이트웨이 정상, 웹 200, 비로그인 API 401, 새 평가 이미지로 `solar-mini4` 5건 실제 실행 성공.
- 공개 URL e2e: `scripts/e2e.py` **38/38**(2026-12-24, rev 55). 관리자 로그인 세션으로 하루짜리 키 3개(`e2e-evaluator`·`e2e-approver`·`e2e-viewer`)를 만들어 쓰고 모두 폐기했다(폐기한 키 401 확인). 실행 요청은 `execute: false` 로 바꿔 보냈다. 스크립트 그대로면 운영에 평가 Job 이 뜬다. 그래서 **Job 실행 경로는 이 e2e 로 확인한 것이 아니다**. 시험 프로젝트는 DB 에서 지웠고 감사 기록은 남겼다.
- 복구 시험: 새 `arg-pg-client` 가 만든 `arg-20261224T013938Z.dump` 를 별도 파드의 빈 PostgreSQL 에 복원했다. 2.6초, 스키마 0022, 테이블 33개·1,346행이 운영과 모두 일치. 운영 DB 서버에는 아무것도 만들지 않았다.
