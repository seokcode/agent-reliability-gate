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
- **DB 를 내려받아야 한다.** 압축을 푼 DB 는 약 1.6 GB 였다(받기 전에 "수백 MB 일 수 있다"고 안내했는데 실제는 더 컸다). CI 에서는 캐시하고 `--skip-db-update` 로 base/head 가 같은 DB 를 쓰게 해야 한다.
- 시나리오: base→head_add(urllib3 1.24.1 추가)는 새 취약점 13건(HIGH 7) → **WARN**, base→head_fix(certifi 수정)는 CRITICAL 1건 해소 → **PASS**. 모든 스캔이 같은 DB(UpdatedAt 2026-11-03T01:30:30Z)를 썼고 pip·npm 이 인식됐다.
- 우리 `requirements.lock` 자체에서 Trivy DB 기준 certifi CRITICAL 1건이 나왔다(개발 담당이 판단할 사안).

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
- 내려받은 Trivy zip 의 sigstore 서명은 검증하지 않았다(체크섬만 확인).
- Trivy 의 스캔 논리 문서 페이지는 404 였다.
- 취약점 **존재 여부**이지 악용 가능성이 아니다. 도달 가능성, 라이선스, 악성 패키지(typosquatting)는 다루지 않는다.
- 시험은 11/3 실제 출력에서 줄인 고정 데이터와 가짜 실행기를 쓴다(`tests/test_vulnscan.py`). CI 에서 스캐너를 실제로 호출하지 않는다.
