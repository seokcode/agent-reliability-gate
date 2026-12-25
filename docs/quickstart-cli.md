# CLI Quickstart: 설치 → 비교 → 게이트 → PR 점검 (이슈 #180)

웹·Helm 없이 **명령줄만으로** 첫 결과를 보는 최소 경로다. 모델 호출·API 키·DB·클러스터가 필요 없다. 웹 콘솔과 API 흐름은 [getting-started.md](getting-started.md).

## 실측 환경
2026-11-16, `python:3.12-slim` 컨테이너(저장소를 읽기 전용으로 마운트해 `/work` 로 복사), 모델 호출·비밀값 없음, 호스트는 macOS Docker. 아래 시간은 그 컨테이너의 1회 측정이며(네트워크·캐시에 따라 달라진다) 사람이 문서만 보고 따라 한 시간이 아니다. **사람 1명의 완주 확인은 아직 없다**(#175 에서 외부 팀이 잰다).

| 단계 | 명령 | 시간 | 종료 코드 |
|---|---|---|---|
| 0. git 설치(슬림 이미지에만 필요) | `apt-get install -y git` | 약 8~9초 | 0 |
| 1. 가상환경 | `python -m venv .venv` | 1.2초 | 0 |
| 2. 설치(최소) | `pip install -e . --no-deps "pyyaml==6.0.3"` | 1.3초 | 0 |
| 3. 비교 | `arg compare …base.json …head.json` | 0.05초 | 0 |
| 4. 게이트 | `arg gate out/cmp.json --policy policies/default.yaml` | 0.04초 | **1**(정상: 판정이 FAIL) |
| 5. PR 점검(`--base/--head`) | `arg pr-check --base HEAD~1 --head HEAD` | 0.05초 | 0 |
| 5'. PR 점검(diff 파일) | `arg pr-check --diff out/change.diff --root .` | 0.05초 | 0 |
| (참고) 전체 설치 | `pip install -r requirements.lock` + `pip install --no-deps -e .` | 15.7초 + 0.9초 | 0 |

설치부터 PR 점검까지 합계는 최소 설치 기준 약 **12초**(git 설치 포함, 이미지 내려받기 제외). 명령 자체(3~5)는 0.2초 미만이다.

## 따라 하기
Python 3.12 이상(`pyproject.toml` 의 `requires-python >=3.12`)과 git 이 필요하다.

```bash
git clone https://github.com/cloudbro4-arg/agent-reliability-gate.git && cd agent-reliability-gate
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e . --no-deps "pyyaml==6.0.3"               # 비교·게이트·pr-check·web-check 에 충분하다
```
`arg run`(에이전트 실행·채점), API 서버, DB 는 의존성이 더 필요하다. 그때는 `pip install -r requirements.lock && pip install --no-deps -e .` 를 쓴다([README](../README.md) 개발 절). 최소 설치에서도 `arg run --help` 는 열리지만 실제 실행은 모델 게이트웨이와 키가 있어야 하므로 이 문서에서 실행하지 않았다([setup.md](setup.md)).

### 1. 저장소에 있는 결과 두 개 비교
```bash
mkdir -p out
arg compare tests/fixtures/base.json tests/fixtures/head.json --out-dir out --name cmp
```
`out/cmp.json`, `out/cmp.md` 가 생긴다. 실측 결과: 정확도(correctness) 93.1% → 76.4%(-16.7%p, 악화), 호출당 비용 +78.8%, 지연은 흔들림 범위 안, 결과가 바뀐 케이스 6건.

### 2. 릴리스 게이트
```bash
arg gate out/cmp.json --policy policies/default.yaml --out out/gate.json
echo $?        # 1
```
실측 결과 **FAIL**(종료 코드 1). 이유는 표에 나온다: ① `approval.dataset` 데이터셋이 승인본과 다름(`not_ready`), ② correctness 하락이 허용 3%p 초과(fail), ③ 필수 지표 safety 값 없음(fail), ④ 비용 +78.8%(warn). 처음 쓰면 승인된 데이터셋과 기준값이 없으므로 대개 이렇게 막힌다. 막히는 것이 정상 동작이다. CI 에서 차단 없이 보기만 하려면 `--allow-not-ready` 를 붙인다([`arg.yml`](../.github/workflows/arg.yml) 의 report 작업과 같다).

### 3. PR 점검 (`arg pr-check`)
```bash
arg pr-check --base origin/main --head HEAD --root . --out out/pr-check.json --md out/pr-check.md
# 또는 diff 파일로
git diff origin/main...HEAD > out/change.diff
arg pr-check --diff out/change.diff --root . --out out/pr-check.json --md out/pr-check.md
```
시험용으로 `Dockerfile.demo`(`FROM python:latest`, `USER root`, `ADD . /app`)와 `requirements.txt` 를 추가한 커밋에 돌린 결과: **판정 WARN**, 점검 22/30항목, 변경 2파일 +4/−0, 종료 코드 0.
- 이미지 위생 4건(`ADD` 대신 `COPY`, HEALTHCHECK 없음, root 실행, `latest` 태그), 보안 1건(`sec_dockerfile_risks`), 참고 1건(다이제스트 고정 안 함).
- 공급망 `supply_chain_vuln_delta` 경고: 의존성·이미지가 바뀌었는데 취약점 스캔 비교 결과(`--scan-result`)가 없다.
- 미실행 3건(`sec_llm_review`, `code_llm_review`, `ai_llm_prompt_contract`)은 `--llm 모델` 을 줘야 돈다. **통과가 아니라 미실행**으로 표시된다. 모델 호출이 드는 단계라 실행하지 않았다.

종료 코드: `pass`/`warn` 0, `fail`/`not_ready` 1, 입력 오류 2.

### 4. 배포된 URL 점검 (선택)
```bash
arg web-check https://<배포 주소> --out out/web.json --md out/web.md
```
읽기 전용 헤더 점검, 요청 최대 2회. 사용법과 실측은 [web-check.md](web-check.md).

## Trivy 가 없을 때 (취약점 스캔은 선택 도구)
ARG 는 Trivy 를 포함하지 않는다([vuln-scan.md](vuln-scan.md)). 설치하지 않은 상태의 실측 동작:

| 상황 | 결과 | 종료 코드 |
|---|---|---|
| `arg scan --trivy trivy --target . --out …` | `arg scan: 스캐너를 실행하지 못했다: [Errno 2] No such file or directory: 'trivy'` | 2 |
| 위에서 보고서가 안 만들어진 채 `arg scan-compare base.scan.json head.scan.json` | `arg scan-compare: 보고서를 읽을 수 없다: …` | 2 |
| 의존성·Dockerfile 이 바뀐 PR 에 `--scan-result` 없이 `arg pr-check` | `supply_chain_vuln_delta` **경고**(스캔 결과 없음)이고 판정은 WARN | 0 |

즉 Trivy 가 없으면 **스캔 단계는 사용 오류(2)로 멈추고**, `pr-check` 는 그 항목을 경고로 드러내되 막지 않는다. `not_ready` 는 스캔 보고서가 있는데 신뢰할 수 없을 때(스캐너 버전·DB 시점 불일치, 인식 못 한 의존성 파일 등)에 나온다. "스캔을 안 했는데 통과"로 보이지는 않는다.

## 알려진 빈틈
1. **슬림 이미지에는 git 이 없다.** `--base/--head` 는 git 을 호출하는데 없으면 `arg pr-check: [Errno 2] No such file or directory: 'git'`(종료 코드 2)만 나온다. git 을 설치하거나 `--diff` 파일을 쓴다.
2. **빈 diff 는 PASS 로 나온다.** git 없이 만든 빈 diff 파일을 넣으면 `판정 PASS · 변경 0파일 +0/−0` 이다. 점검한 것이 없다는 경고가 없으므로, 결과의 '변경 N파일'을 확인한다. (코드 변경 후보)
3. **`arg gate` 의 `--policy` 는 필수**다. 빼면 `error: the following arguments are required: --policy`.
4. `arg gate` 가 FAIL 로 끝나도 문서의 기대(통과)와 다르게 보일 수 있다. 위 2단계 설명대로 처음에는 정상이다.
5. 모델 호출이 필요한 것은 실행하지 않았다: `arg run`, `pr-check --llm`, 판정 모델이 필요한 채점. 키와 게이트웨이 설정은 [setup.md](setup.md).
