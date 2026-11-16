# 외부 도구 어댑터 계약 (Trivy · ZAP · SARIF)

ARG 는 탐지 도구를 직접 키우지 않는다. 성숙한 외부 도구가 이미 만든 보고서를 읽어 **base→head 의 변화**로 판정하고, 모르면 통과시키지 않는다(`not_ready`).

| 어댑터 | 명령 | 입력 | 문서 |
|---|---|---|---|
| Trivy | `arg scan-compare` | Trivy JSON | [vuln-scan.md](vuln-scan.md) |
| ZAP | `arg zap-diff` | ZAP traditional-json | [zap-diff.md](zap-diff.md) |
| SARIF 2.1.0 | `arg sarif-compare` | CodeQL, Semgrep 등 SARIF 를 내는 모든 도구 | 아래 |

## 공통 계약
1. **입력은 이미 만든 보고서 파일 두 개**(base, head). 어댑터는 스캐너를 실행하지 않는다.
2. **정규화 키로 비교**한다. 점수가 아니라 새로 생김 / 없어짐 / 변화 없음을 센다. 기존 결함은 PR 책임이 아니다.
3. **판정은 pass · warn · fail · not_ready** 네 가지. 종료 코드는 pass·warn=0, fail·not_ready=1, 입력 오류=2.
4. **출력 JSON 은 `decision`, `reasons`, `delta.new_by_severity` 를 가진다.** `arg pr-check --scan-result <out.json>` 이 읽는다. 단 `supply_chain_vuln_delta`(의존성·이미지 변경 근거)는 **의존성·이미지 취약점 스캐너**(Trivy·Grype·OSV-Scanner 등) 결과만 근거로 받는다 — 코드 SAST(Semgrep·CodeQL)의 pass 는 의존성을 스캔했다는 뜻이 아니라서 fail 로 본다(`warn`·`not_ready` 도 pr-check 에서는 통과가 아니다).
5. **스캔이 없거나 실패했으면 절대 pass 가 아니다.**

### 공통 not_ready 규칙
| 상황 | Trivy | ZAP | SARIF |
|---|---|---|---|
| 도구 이름·버전이 base 와 head 에서 다르다 | 스캐너 버전·DB 시점 불일치 | ZAP 버전·점검 대상 불일치 | 도구 이름·버전 불일치(`--allow-drift` 로 완화) |
| 스캔이 실패했거나 일부만 했다 | 기대 생태계 누락(`--expect`) | head 점검 범위(endpoint) 70% 미만 | `executionSuccessful=false`, 또는 `toolExecutionNotifications` 에 level=error |
| 결과가 없다 | 결과 없음 | 점검 대상 site 없음 | run 이 없거나 run 에 `results` 키가 없음 |

`--allow-drift` 는 버전·대상 불일치만 낮춘다. SARIF 의 실행 실패·결과 없음은 `--allow-drift` 로도 풀리지 않는다. `results: []`(키는 있고 비어 있음)는 "깨끗함", 키가 없으면 "모름"이다.

## `arg sarif-compare`
```bash
arg sarif-compare base.sarif head.sarif [--fail-on error] [--warn-on warning] [--allow-drift] --out out/sarif.json --md out/sarif.md
arg pr-check ... --scan-result out/sarif.json     # 의존성 근거로는 Trivy 등 SCA 가 만든 SARIF 만 인정된다
```
- 판정: `--fail-on`(기본 error) 이상의 **새** 지적이면 fail, `--warn-on`(기본 warning) 이상이면 warn, 아니면 pass.
- 수준: `result.level`, 없으면 결과가 가리키는 규칙의 `defaultConfiguration.level` — 규칙은 `tool.driver.rules` 와 `tool.extensions[].rules`(CodeQL 쿼리 팩)에서 `rule.index`·`toolComponent.index` 또는 `ruleId` 로 찾는다(CodeQL 형태는 합성 fixture 로만 시험했다). 규칙에 수준이 없으면 SARIF 기본값 warning. **규칙을 찾지 못하면 UNKNOWN** 이고, UNKNOWN 인 새 지적이 있으면 `not_ready`(낮은 수준으로 가정하지 않는다).
- 같은 자리의 지적이라도 수준이 오르면(warning → error) 새 지적으로 센다. run 이 여럿이면 도구별 `이름@버전` 짝으로 비교한다. `invocations` 가 없으면 실행 성공 여부를 모른다는 주의를 남긴다.
- 정규화 키: (규칙 id, 파일, 시작 줄, 메시지 해시). 경로는 `file://`·`./`·역슬래시를 정리한다.
- **줄 이동**: 코드가 밀려 줄만 바뀐 지적은 (규칙 id, 파일, 메시지 해시)가 같은 새/없어짐 쌍으로 보고 변화에서 뺀다. 개수는 `delta.moved_count` 로 보인다.
- 메시지 본문은 해시와 160자 발췌만 보관한다.

### 한계
- 스캔 범위(본 파일 수)는 SARIF 에 표준 필드가 없어 비교하지 못한다. base·head 를 같은 설정·같은 경로로 돌려야 한다.
- 같은 파일에서 같은 규칙·같은 메시지가 여러 곳이면 이동 짝짓기가 어긋날 수 있다(개수 기준으로만 맞춘다).

## 실측: Semgrep 자체 baseline 모드와의 동등성 (2026-11, Semgrep 1.185.0)
이 저장소의 두 커밋(`f179476` → `f33fd7f`, 60 커밋 차이)의 `arg/` 를 로컬 규칙([examples/semgrep-demo-rules.yml](examples/semgrep-demo-rules.yml), 레지스트리·로그인 불필요)으로 스캔했다.

| | 새 지적 | 없어짐 |
|---|---|---|
| `arg sarif-compare base.sarif head.sarif` | **22**(ERROR 3 + WARNING 19) | 0 |
| `semgrep --baseline-commit <base>` | **22**(subprocess-run 3 + json-loads 19) | (baseline 모드는 새 지적만 보고) |

두 값이 같다. 이 구간에는 줄만 밀린 지적이 24건 있었고 ARG 는 이를 `moved_count` 로 빼서 새 지적에 섞지 않았다. 없어짐 쪽 검증은 base 에서 `--baseline-commit <head>` 로 돌려 0건임을 확인했고 ARG 도 0건이다(양방향 변화가 있는 구간에서의 검증은 하지 않았다).

```bash
python3 -m venv /tmp/sgvenv && /tmp/sgvenv/bin/pip install semgrep
BASE=$(git rev-parse HEAD~60); HEAD=$(git rev-parse HEAD)
git worktree add --detach /tmp/wt_base $BASE; git worktree add --detach /tmp/wt_head $HEAD
R=$PWD/docs/examples/semgrep-demo-rules.yml
S="/tmp/sgvenv/bin/semgrep scan --config $R --metrics off --disable-version-check --quiet"
(cd /tmp/wt_base && $S --sarif --output /tmp/sg_base.sarif arg)
(cd /tmp/wt_head && $S --sarif --output /tmp/sg_head.sarif arg)
(cd /tmp/wt_head && $S --baseline-commit $BASE --json --output /tmp/sg_baseline.json arg)
arg sarif-compare /tmp/sg_base.sarif /tmp/sg_head.sarif --out /tmp/sg_cmp.json
python3 -c "import json;print(len(json.load(open('/tmp/sg_baseline.json'))['results']))"
```
