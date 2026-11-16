# 취약점 스캐너 어댑터 (이슈 #150)

PR 이 의존성이나 이미지를 바꿨을 때 **"이 PR 이 새 취약점을 들여왔는가"** 를 base/head 두 번 스캔해 비교한다. 취약점 데이터베이스(DB)를 직접 만들 수는 없으므로 외부 스캐너 **Trivy** 를 선택 도구로 붙였다. ARG 에는 Trivy 가 포함되지 않으며 사용자의 CI 러너에 설치해 **경로를 명시**해 실행한다(셸을 거치지 않는다).

## 용어
- **스캐너**: 설치된 패키지 목록을 취약점 DB 와 대조하는 도구(Trivy).
- **DB 시점(UpdatedAt)**: 취약점 DB 가 만들어진 시각. base 와 head 를 서로 다른 DB 로 스캔하면 PR 과 무관한 새 취약점이 "PR 이 만든 것"으로 보인다.
- **생태계(ecosystem)**: pip, npm 같은 패키지 종류. 스캐너가 인식하지 못한 파일의 취약점은 보고서에 아예 나오지 않는다(= "없음"처럼 보이는 위험).

## 사용
```bash
arg scan --trivy <trivy 경로> --target <base 폴더> --out out/base.scan.json --cache-dir <DB 캐시> --skip-db-update
arg scan --trivy <trivy 경로> --target <head 폴더> --out out/head.scan.json --cache-dir <DB 캐시> --skip-db-update
arg scan-compare out/base.scan.json out/head.scan.json --expect pip,npm --out out/scan.json --md out/scan.md
arg pr-check --diff pr.diff --scan-result out/scan.json
```
- 판정: 새 취약점이 `--fail-on`(기본 CRITICAL) 이상이면 fail, `--warn-on`(기본 HIGH) 이상이면 warn, 아니면 pass. base 에 이미 있던 취약점은 PR 의 책임이 아니다. `--only-fixed` 는 수정 버전이 있는 것만 센다.
- fail 과 not_ready 는 종료 코드 1, 보고서를 읽지 못하는 등 사용 오류는 2.
- Trivy 가 없거나 경로가 틀리면 `arg scan` 이 `스캐너를 실행하지 못했다` 로 종료 코드 2 로 멈추고 보고서를 만들지 않는다(not_ready 가 아니다). 그 상태로 `arg pr-check` 를 `--scan-result` 없이 돌리면 `supply_chain_vuln_delta` 경고가 난다. 실측: [quickstart-cli.md](quickstart-cli.md).
- 이미지는 `--kind image --target <이미지 이름>`(로컬에 이미지가 있어야 한다).

## 모르면 통과시키지 않는다 (not_ready)
비교 결과를 믿을 수 없는 경우는 판정이 아니라 `not_ready` 로 드러낸다.

| 상황 | 이유 |
|---|---|
| 스캐너 버전이 다르다 | 같은 입력도 다른 결과가 나올 수 있다 |
| DB 시점이 다르거나 모른다(`--allow-db-drift` 로 주의만 표시) | 새 취약점이 PR 때문인지 DB 갱신 때문인지 구분 불가 |
| head 에서 base 가 보던 생태계가 사라졌다 | 의존성 파일을 못 읽게 됐을 수 있다 |
| `--expect` 한 생태계가 없다 | 비어 있는 스캔을 "취약점 없음"으로 읽는 사고 방지 |
| 인식하지 못한 의존성 파일이 있다 | 아래 `requirements.lock` 사각지대 |
| 스캔한 패키지가 0개다 | 아무것도 보지 못한 스캔 |

## 실제로 실행해서 알게 된 것 (11/3, Trivy v0.76.1)
- **`requirements.lock` 은 기본으로 무시된다.** Trivy 는 `requirements.txt` 만 pip 의존성 파일로 인식한다. 이름을 `--file-patterns pip:requirements.*\.lock` 으로 알려 주지 않으면 우리 저장소의 `requirements.lock` 은 조용히 스캔에서 빠졌다. 그래서 `arg scan` 이 기본으로 이 패턴을 넘기고, 그래도 인식되지 못한 파일은 보고서에 기록해 `scan-compare` 가 not_ready 로 막는다.
- **DB 를 내려받아야 한다.** 압축을 푼 DB 는 약 1.6 GB 였다(받기 전에 "수백 MB 일 수 있다"고 안내했는데 실제는 더 컸다). CI 에서는 캐시하고 `--skip-db-update` 로 base/head 가 같은 DB 를 쓰게 해야 한다. 방법과 결정은 아래 'CI 에서 취약점 DB 캐시' 절.
- 시나리오: base→head_add(urllib3 1.24.1 추가)는 새 취약점 13건(HIGH 7) → **WARN**, base→head_fix(certifi 수정)는 CRITICAL 1건 해소 → **PASS**. 모든 스캔이 같은 DB(UpdatedAt 2026-11-03T01:30:30Z)를 썼고 pip·npm 이 인식됐다.
- 우리 `requirements.lock` 자체에서 Trivy DB 기준 certifi CRITICAL 1건이 나왔다(개발 담당이 판단할 사안).

## CI 에서 취약점 DB 캐시 (이슈 #172 결정)

### 결정

**DB 는 클러스터가 아니라 CI 러너에서 캐시한다.** GitHub Actions 의 `actions/cache` 에 DB 시점을 키로 저장하고, base 와 head 두 스캔이 **같은 캐시 폴더를 `--skip-db-update` 로** 읽는다.

### 왜 클러스터(PVC)가 아닌가

- Trivy 는 ARG 에 포함되지 않고 사용자의 CI 러너나 CLI 에서 `arg scan` 이 실행한다(이 문서 첫머리). API·평가 Job·Helm 차트는 `arg scan` 을 호출하지 않는다(`arg/executors.py`, `arg/job_entry.py`, `arg/api/`, `deploy/` 에서 Trivy 호출 없음. `deploy/helm/README.md` 의 Trivy 언급은 이미지 게시 파이프라인 설명뿐).
- 그래서 클러스터에 DB 용 영구 볼륨을 두어도 스캔은 그것을 읽지 못한다. 캐시는 스캔이 도는 곳에 있어야 한다.

### 설계

| 요소 | 내용 |
|---|---|
| 키 | `trivy-db-<DB 시점>`. DB 시점은 받은 DB 의 `db/metadata.json` 의 `UpdatedAt`(`arg scan` 이 보고서에도 기록하는 값, `arg/vulnscan.py` `_db_meta`)에서 숫자·`T`·`Z` 만 남긴 문자열 |
| 저장하는 곳 | **기본 브랜치에서 도는 예약 작업 하나만** 캐시를 저장한다. 공식 문서도 브랜치 간 캐시 접근에 제한이 있어 기본 브랜치에서 갱신해 두는 방식을 권한다([trivy-action README](https://github.com/aquasecurity/trivy-action) 'Cache'). PR 작업은 `actions/cache/restore` 만 쓰고 저장하지 않는다(신뢰할 수 없는 PR 코드가 캐시를 오염시키지 못하게. GitHub 의 [캐시 보안 권고](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching) 'Best practices for using caches securely' 취지) |
| 읽는 곳 | PR 작업. 접두사 `trivy-db-` 로 복원하고(`restore-keys`), 맞는 캐시가 없을 때만 한 번 내려받는다 |
| 같은 DB 보장 | 한 작업 안에서 base 와 head 를 **같은 `--cache-dir`** 로 스캔한다. 둘 다 `--skip-db-update`. 어긋나면 `arg scan-compare` 가 DB 시점 불일치로 `not_ready` 를 낸다(`arg/vulnscan.py`, 위 표) |
| 첫 실행 | 캐시가 비어 있으면 `--skip-db-update` 는 실패한다. 로컬 Trivy 0.76.1 로 확인: `The first run cannot skip downloading DB`. 그래서 캐시가 없으면 `--download-db-only` 로 먼저 받는다 |

예시(이 저장소의 워크플로에는 아직 넣지 않았다. 스캔 단계는 #193 이후 정할 일이다):

```yaml
# .github/workflows/trivy-db-refresh.yml — 기본 브랜치에서 매일 DB 를 받아 캐시에 저장
on:
  schedule: [{cron: "0 0 * * *"}]
  workflow_dispatch: {}
jobs:
  refresh:
    runs-on: ubuntu-latest
    steps:
      # Trivy 설치는 아래 '스캐너 배포본 서명 검증' 절처럼 고정 버전과 서명 검증을 쓴다
      - run: trivy --cache-dir .cache/trivy image --download-db-only
      - id: db
        run: echo "stamp=$(jq -r .UpdatedAt .cache/trivy/db/metadata.json | tr -dc '0-9TZ')" >> "$GITHUB_OUTPUT"
      - uses: actions/cache/save@v4
        with: {path: .cache/trivy, key: "trivy-db-${{ steps.db.outputs.stamp }}"}
```

```yaml
# PR 스캔 작업의 일부
- uses: actions/cache/restore@v4
  id: trivydb
  with:
    path: .cache/trivy
    key: trivy-db-none            # 정확히 맞는 키는 없으므로 항상 restore-keys 로 복원
    restore-keys: trivy-db-
- name: 캐시가 없을 때만 DB 를 한 번 받는다(저장은 하지 않는다)
  if: steps.trivydb.outputs.cache-matched-key == ''
  run: trivy --cache-dir .cache/trivy image --download-db-only
- run: |
    arg scan --trivy "$(command -v trivy)" --target base --out out/base.scan.json --cache-dir .cache/trivy --skip-db-update
    arg scan --trivy "$(command -v trivy)" --target head --out out/head.scan.json --cache-dir .cache/trivy --skip-db-update
    arg scan-compare out/base.scan.json out/head.scan.json --expect pip,npm --out out/scan.json --md out/scan.md
```

위 두 조각은 문법과 옵션을 공식 문서로 맞춘 예시이며 GitHub Actions 에서 실행해 본 것이 아니다. 확인한 것은 `--skip-db-update` 첫 실행 실패(로컬)와 아래 출처의 내용뿐이다.

### 한계와 주의

- **크기:** 압축을 푼 DB 는 약 1.6 GB 였다(11/3 실측). 캐시에 저장되는 압축 크기는 재지 않았다. GitHub 저장소 캐시는 기본 10 GB 이고 7일 동안 접근이 없으면 삭제된다([GitHub 문서](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching)). DB 시점마다 새 키가 생기므로 예약 작업이 하루 한 번이어도 항목이 쌓이면 오래된 것부터 밀려난다.
- **오래된 DB:** 캐시를 쓰면 PR 이 며칠 전 DB 로 스캔될 수 있다. 같은 DB 로 비교하므로 "이 PR 이 새로 들인 취약점" 판정은 일관되지만, 최근에 공개된 CVE 는 놓친다. 보고서의 DB 시점으로 확인한다.
- **Java DB:** 이 문서의 범위(pip·npm)에서는 쓰지 않았다. Java 의존성을 스캔하면 `--download-java-db-only` 도 필요하다([Trivy DB 문서](https://trivy.dev/docs/latest/guide/configuration/db/)).
- **이미지 게시 파이프라인:** `publish-images.yml` 의 Trivy 단계는 `aquasecurity/trivy-action` 을 따로 쓰며 이 설계의 대상이 아니다.

## 스캐너 배포본 서명 검증 (#181)

공급망을 점검하는 도구 자신이 바꿔치기되면 결과도 믿을 수 없다. `arg scan` 에 릴리스 아카이브와 sigstore 번들을 주면 **서명을 검증한 뒤에만** 스캔한다.

```sh
# Trivy 릴리스 파일과 번들(v0.68.1 부터 모든 릴리스 파일에 <파일>.sigstore.json 이 붙는다)
curl -LO https://github.com/aquasecurity/trivy/releases/download/v0.76.1/trivy_0.76.1_macOS-ARM64.tar.gz
curl -LO https://github.com/aquasecurity/trivy/releases/download/v0.76.1/trivy_0.76.1_macOS-ARM64.tar.gz.sigstore.json
tar xzf trivy_0.76.1_macOS-ARM64.tar.gz trivy
arg scan --trivy ./trivy --target . --out head.json \
  --verify-asset trivy_0.76.1_macOS-ARM64.tar.gz --verify-bundle trivy_0.76.1_macOS-ARM64.tar.gz.sigstore.json --trivy-version v0.76.1
arg scan-compare base.json head.json --require-verified-scanner     # 한쪽이라도 미검증이면 not_ready
```

- 검증: `cosign verify-blob --bundle … --certificate-identity https://github.com/aquasecurity/trivy/.github/workflows/reusable-release.yaml@refs/tags/<태그> --certificate-oidc-issuer https://token.actions.githubusercontent.com`. 서명 주체는 패턴이 아니라 **그 태그의 릴리스 워크플로 하나로 정확히** 고정한다([Trivy 공식 문서](https://trivy.dev/docs/latest/getting-started/signature-verification/), 2026-11-15 확인).
- 그다음 `--trivy` 로 실행할 파일이 **서명된 아카이브 안의 실행 파일과 같은지**(sha256) 대조한다. 서명은 아카이브를 보증할 뿐이라, 다른 경로의 실행 파일을 돌리면 의미가 없다.
- 어느 단계든 실패하면 스캔하지 않고 보고서도 만들지 않는다(종료 코드 1, NOT READY). cosign 이 없어도 실패다(모르면 통과시키지 않는다). 검증 결과는 보고서 `_arg.scanner_verification` 에 남고, `scan-compare --require-verified-scanner` 는 검증한 버전과 보고서의 스캐너 버전이 다르면 not_ready.
- 검증과 실행 사이 바꿔치기(TOCTOU) 방지: 아카이브를 한 번만 메모리로 읽고, cosign 은 그 바이트의 비공개 사본(임시 폴더 0700)을 검증한다. 스캔은 **같은 바이트에서 꺼낸 실행 파일 사본(0500)** 으로 하고 끝나면 지운다. `--trivy` 경로는 대조에만 쓰고 실행하지 않는다.
- cosign 은 ARG 에 포함되지 않은 외부 도구다. CI 에서는 `--cosign` 을 **절대 경로**로 주고 cosign 자체도 고정 버전·체크섬으로 설치한다(PATH 의 가짜 cosign 이 0 만 돌려줘도 통과하기 때문).
- 보고서의 `_arg.scanner_verification` 은 **자기 신고 기록**이다(서명된 증명이 아니다). 누구나 JSON 에 `verified: true` 를 쓸 수 있으므로, 비교는 직접 `arg scan --verify-…` 로 만든 보고서끼리 한다.

실제로 돌린 결과(2026-11-15, cosign v3.1.4, Trivy v0.76.1 macOS-ARM64):

| 경우 | 결과 |
|---|---|
| 공식 릴리스 아카이브 + 그 안의 실행 파일 | 서명 검증됨 → 스캔 실행(종료 코드 0) |
| 같은 아카이브 + Homebrew 로 설치한 trivy | NOT READY: 실행 파일 sha256 불일치(Homebrew 는 직접 빌드한 바이너리라 서명된 배포본과 다르다) |
| 아카이브 끝에 1바이트 덧붙임 | NOT READY: `invalid signature when validating ASN.1 encoded signature` |
| `--trivy-version v0.76.0` (태그 불일치) | NOT READY: `expected SAN value …@refs/tags/v0.76.0, got …v0.76.1` |
| 미검증 보고서와 검증된 보고서를 `--require-verified-scanner` 로 비교 | NOT READY(`스캐너 서명 미검증`), 둘 다 검증되면 PASS |

시험은 cosign 을 가짜로 바꿔 같은 경우를 확인한다(`tests/test_vulnscan_verify.py`).

## 이미지 전후 비교 실사례 (2026-11-15, #152)

같은 DB(시점 2026-11-15T07:02:44Z, `--skip-db-update`)로 배포 중이던 이미지(`3663c6c42e5b`)와 수정 빌드를 `arg scan` → `arg scan-compare` 로 비교했다.

| 대상 | 원인 | 수정 | CRITICAL | HIGH | 합계 |
|---|---|---|---|---|---|
| `requirements.lock` | certifi 2026.7.22 (GHSA-6q48-6c7w-9gw2) | 2026.10.23 | 1 → 0 | 0 → 0 | 3 → 2 |
| `arg-api` (debian·python-pkg) | 같은 certifi + 베이스 이후 Debian 보안 갱신 | lock 갱신 + 빌드 때 `apt-get upgrade` | 1 → 0 | 49 → 47 | 218 → 214 |
| `arg-web` (alpine) | brotli-libs 1.2.0-r0 (CVE-2026-111497) 등. 상위 `nginx-unprivileged:1.29-alpine` 태그가 Alpine 3.23.4 에 머물러 있었다 | 빌드 때 `apk upgrade` 후 다시 비루트(UID 101) | 1 → 0 | 56 → 0 | 238 → 0 |

- 판정은 세 건 모두 PASS(새로 생긴 취약점 0).
- `arg-api` 에 남은 HIGH 47건은 모두 Debian 에 **수정 버전이 없다**(`FixedVersion` 없음). 베이스 이미지 교체(더 작은 배포판 등)는 별도 판단이다.
- 상위 베이스 태그를 다시 받아도(`docker pull`) 갱신되지 않았다 — 태그가 보안 갱신을 따라오지 않으면 빌드 때 갱신해야 한다.

## PR 점검과의 연결
영역 `supply_chain` 의 `supply_chain_vuln_delta`(`settings.dependency_globs` 의 파일이 바뀐 PR):
- `--scan-result` 가 없으면 **fail(경고 수준)** — "비교 결과가 없다". 의존성 파일이 바뀌지 않았으면 `na`.
- 비교 판정 pass→pass, warn→경고, fail→fail, not_ready→경고(이유 표시).

## 우리 구현으로 가는 길 (스케치)
패키지 목록 추출 → PURL(패키지 식별자) 생성 → 공개 자문 데이터(GHSA 등)와 버전 범위 대조 → 수정 버전·심각도. 지금은 Trivy 가 이 일을 하고, 어댑터 경계(`load_report`)가 정규화한 형식(`id, package, installed, fixed, severity, ecosystem`)만 ARG 가 안다. 나중에 자체 구현으로 바꿔도 비교·정책 층은 그대로다. (이 스케치는 실행 관찰과 일반 지식이며 Trivy 코드를 가져오지 않았다.)

## 한계 / 확인하지 못한 것
- 이미지 스캔: 로컬 이미지 `arg-api:dev`(패키지 198, debian·python-pkg), `arg-web:dev`(71, alpine)를 `--kind image` 로 스캔해 보고서 생성과 읽기를 확인했다(같은 이미지끼리 비교는 pass). 서로 다른 두 빌드의 전후 비교 실사례는 위 '이미지 전후 비교 실사례'(#152).
- Trivy 의 스캔 논리 문서는 예전 주소가 404 였다. 대체 출처는 아래 '참고 출처'.
- 취약점 **존재 여부**이지 악용 가능성이 아니다. 도달 가능성, 라이선스, 악성 패키지(typosquatting)는 다루지 않는다.
- 시험은 11/3 실제 출력에서 줄인 고정 데이터와 가짜 실행기를 쓴다(`tests/test_vulnscan.py`). CI 에서 스캐너를 실제로 호출하지 않는다.

## 참고 출처 (2026-11-16 `curl -sIL` 로 HTTP 상태 확인)

이 문서의 링크는 모두 200 이었다. 위에서 말한 404 문서의 원래 주소는 이 문서에 기록돼 있지 않아 확정하지 못했다. Trivy 문서 사이트에는 `trivy.dev/docs/latest/docs/...` 처럼 `docs` 가 겹치는 주소가 404 였고(`.../docs/latest/docs/scanner/vulnerability/` 확인), 각 페이지의 canonical 로 표시된 `trivy.dev/v0.76/...` 주소도 404 였다. 아래 주소는 실제로 열리는 것만 적었다.

| 용도 | 출처 | 상태 |
|---|---|---|
| 스캔 논리(OS·언어별 패키지 탐지, 데이터 소스, 탐지 동작) | [Trivy 문서: Vulnerability](https://trivy.dev/docs/latest/guide/scanner/vulnerability/) | 200 |
| DB 관리(`--skip-db-update`, `--download-db-only`, 위치) | [Trivy 문서: Databases](https://trivy.dev/docs/latest/guide/configuration/db/) | 200 |
| 서명 검증 | [Trivy 문서: Signature Verification](https://trivy.dev/docs/latest/getting-started/signature-verification/) | 200 |
| CI 에서 DB 캐시 예시 | [aquasecurity/trivy-action README](https://github.com/aquasecurity/trivy-action) | 200 |
| `actions/cache` 복원 입력·출력 | [actions/cache restore](https://github.com/actions/cache/blob/main/restore/README.md) | 200 |
| 캐시 범위·크기·삭제 규칙 | [GitHub 문서: Dependency caching](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching) | 200 |
