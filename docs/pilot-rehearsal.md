# 외부 파일럿 리허설: 공개 저장소 3곳에 `arg pr-check` 적용 (이슈 #175)

**한 줄 결론.** 공개 Python 저장소 3곳의 최근 병합 PR 30건에 규칙 항목만으로 `arg pr-check` 를 돌렸다. 판정은 pass 20 · warn 10 · fail 0 · not_ready 0 이다. warn 10건을 diff 로 직접 확인하니 참 경고 0건, 오탐 9건, 불명확 1건이었다. 설치부터 첫 점검까지는 깨끗한 컨테이너에서 약 12초(이미지 내려받기 제외)였다. **이것은 외부 팀 실사용이 아니라 대안(공개 저장소 적용 사례)이다.** 외부 팀 모집은 사람이 해야 해서 남아 있다.

## 방법
- 실행일 2026-11-16. ARG 는 이 저장소 `main` 의 `7dc6cb9`.
- 저장소마다 `gh pr list -R <repo> --state merged --limit 10` 으로 병합된 최근 PR 10건을 받았다(전부 squash 병합이라 `<merge>^1` 이 base).
- PR 마다 clone 폴더에서 `arg pr-check --base <merge>^1 --head <merge> --root . --out <json>` 을 돌렸다. **`--llm` 은 쓰지 않았다**(모델 호출·키 없음). LLM 항목 3개는 `not_run` 이고 PR 마다 같다.
- 저장소마다 `arg gate-stats <폴더> --format json` 으로 집계했다(결과 `docs/pilot-data/gate-stats-*.json`, PR 별 요약 `docs/pilot-data/pr-results.tsv`).
- fail/warn 항목은 `git diff` 로 해당 줄을 열어 참(TP)·오탐(FP)·불명확로 분류했다. 병합된 PR 이므로 "문제 없음"의 증거로 쓰지 않았다. pass 쪽 미탐은 의존성 파일 규칙만 따로 확인했다.

## 저장소 선정
| 저장소 | 라이선스 | 선정 이유 |
|---|---|---|
| [aio-libs/aiohttp](https://github.com/aio-libs/aiohttp) | Apache-2.0 | 비동기 HTTP 클라이언트/서버. Dockerfile(`tools/testing/`, `tests/autobahn/`)과 Actions 워크플로 10개가 있고 최근 push 가 2026-11-14 로 활발하다 |
| [fastapi/fastapi](https://github.com/fastapi/fastapi) | MIT | 대표적 웹 프레임워크. 워크플로 19개, 별 10만 이상, 최근 push 2026-11-15. Dockerfile 은 없다 |
| [tiangolo/typer](https://github.com/tiangolo/typer) | MIT | CLI 라이브러리. `scripts/docker/Dockerfile` 과 워크플로 16개, 중형 크기. 병합된 PR 이 작고 많아 표본 구성이 다르다 |

선정 한계: 요청한 "Dockerfile 이 있는 Python 저장소"를 모두 만족한 것은 aiohttp·typer 뿐이다. 최근 10건 PR 안에는 Dockerfile 을 바꾼 PR 이 없어서 **이미지 위생 항목(5개)은 3곳 모두 해당 없음(na)** 이었다. fastapi/pydantic 은 Dockerfile 이 없고, transformers 는 Apache-2.0 이지만 저장소가 너무 커서 뺐다.

## 저장소별 결과

| 저장소 | PR | pass | warn | fail | not_ready | not_run(PR 당 항목) | 점검한 항목 |
|---|---|---|---|---|---|---|---|
| aiohttp | 10 | 10 | 0 | 0 | 0 | 3 (`sec_llm_review`, `code_llm_review`, `ai_llm_prompt_contract`) ×10 | 16/30 |
| fastapi | 10 | 4 | 6 | 0 | 0 | 같은 3개 ×10 | 16/30 |
| typer | 10 | 6 | 4 | 0 | 0 | 같은 3개 ×10 | 16/30 |
| **합계** | 30 | 20 | 10 | 0 | 0 | 90건 | |

`not_run` 은 통과가 아니라 미실행이다. 규칙 항목만으로는 점검이 30개 중 16개(나머지는 해당 없음 11 + 미실행 3)다. 이 표본에서 not_ready 비율은 0%였고, 이는 `required` 항목을 켠 체크리스트를 쓰지 않은 기본 체크리스트 결과다.

참고: aiohttp 의 #14375/#14376/#14377 과 #14369/#14370 은 같은 변경의 master·릴리스 브랜치 백포트라서 독립 표본이 아니다. 독립 표본 수는 25건에 가깝다.

## warn 10건 수동 검토

| 저장소 PR | 항목 | 분류 | 한 줄 이유 |
|---|---|---|---|
| fastapi #16735 | code_source_without_tests | 오탐 | `fastapi/__init__.py` 의 `__version__` 한 줄 + 릴리스 노트(버전 올리기) |
| fastapi #16738 | code_source_without_tests | 오탐 | 위와 같음 |
| fastapi #16740 | code_source_without_tests | 오탐 | 위와 같음 |
| fastapi #16747 | code_source_without_tests | 오탐 | 위와 같음 |
| fastapi #16775 | code_source_without_tests | 오탐 | 위와 같음 |
| typer #2007 | code_source_without_tests | 오탐 | `typer/__init__.py` 의 `__version__` 한 줄 |
| typer #2015 | code_source_without_tests | 오탐 | 위와 같음 |
| typer #2012 | code_source_without_tests | 오탐 | `scripts/docs.py` 128줄 삭제(추가 0줄). 삭제된 개발 보조 스크립트는 테스트할 대상이 없다 |
| fastapi #16746 | code_large_change | 불명확 | 추가 1180줄(기준 800)은 사실이다. 그중 948줄이 테스트 파일이고 소스는 약 190줄. 큰 PR 이라는 신호는 맞으나, 테스트 줄을 세는 것이 규칙의 의도인지는 정해져 있지 않다 |
| typer #2010 | ai_regression_evidence | 오탐 | `docs/tutorial/prompt.md` 가 LLM 프롬프트로 잡혔다. 실제는 CLI 입력(`typer.prompt`)을 설명하는 문서이고 변경은 예제 파일 이름 치환 |

참 경고(TP)는 0건이다. 이 표본의 PR 이 전부 maintainers 가 병합한 것이므로 "참 경고가 없다"는 규칙이 정확하다는 뜻이 아니다. 아래 미탐 1건처럼 안 잡은 쪽에 문제가 있었다.

### 규칙별 오탐
| 규칙 | 경고 수 | 오탐 | 불명확 | 참 | 오탐률(오탐/경고) |
|---|---|---|---|---|---|
| `code_source_without_tests` | 8 | 8 | 0 | 0 | 100% (8/8) |
| `code_large_change` | 1 | 0 | 1 | 0 | 0%, 불명확 100% (표본 1) |
| `ai_regression_evidence` | 1 | 1 | 0 | 0 | 100% (표본 1) |
| 나머지 규칙 | 0 | - | - | - | 경고가 없어 측정 불가 |
| **전체** | 10 | 9 | 1 | 0 | **90% (9/10)** |

규칙 수준 오탐률은 이번 표본에서 추정만 가능하다. `code_source_without_tests` 는 8건이지만 7건이 릴리스 PR 같은 한 가지 모양이라 일반 오탐률이 아니다. `code_large_change` 와 `ai_regression_evidence` 는 표본 1건이라 비율을 말할 수 없다.

### 미탐 1건 (pass 쪽 확인)
- aiohttp #14361(`Bump click`), #14372(`Bump filelock`)는 `requirements/dev.txt` 등 의존성 버전을 바꿨는데 `supply_chain_vuln_delta` 가 `na`(해당 없음)이고 판정이 pass 다. `dependency_globs` 의 `**/requirements*.txt` 가 `requirements/` 폴더 안의 `dev.txt` 를 못 잡는다(`checklist.match("requirements/dev.txt", …)` 가 False). 의존성 PR 이 경고 없이 지나간다.

### 열어 둔 이슈
- #284 `code_source_without_tests` 버전 올리기·삭제 PR 오탐
- #285 `ai_regression_evidence` 가 `*prompt*.md` 문서를 LLM 프롬프트로 본다
- #286 `supply_chain_vuln_delta` 가 `requirements/` 폴더 안 파일을 놓친다(미탐)

규칙은 이 PR 에서 바꾸지 않았다.

## 설치 시간 (깨끗한 컨테이너)
`docker run --rm python:3.12-slim` 에서 측정한 1회 값이다(2026-11-16, macOS Docker, 네트워크 포함, 이미지 내려받기 제외). 이 저장소는 비공개라 `git archive HEAD` 로 만든 tar 를 읽기 전용으로 마운트해 풀었다. 외부 팀은 `git clone` 이 한 단계 더 든다(권한 필요).

| 단계 | 시간 | 종료 코드 |
|---|---|---|
| 0. `apt-get update && apt-get install git` (슬림 이미지에만 필요) | 7.3초 | 0 |
| 1. `python -m venv .venv` | 1.2초 | 0 |
| 2. `pip install -e . --no-deps "pyyaml==6.0.3"` | 1.4초 | 0 |
| 3. 대상 저장소 clone (typer, `--filter=blob:none`) | 1.6초 | 0 |
| 4. `arg pr-check` (typer #2013) | 0.5초 | 0 (pass) |
| 합계 | 약 12초 | |

[quickstart-cli.md](quickstart-cli.md) 의 12초와 같은 규모다. 사람이 문서를 읽고 따라 하는 시간은 재지 않았다.

## 한계
1. **규칙 항목만 돌렸다.** LLM 항목 3개는 `not_run` 이라 보안·코드·프롬프트 약속의 의미 점검은 이 결과에 없다.
2. **maintainers 가 병합한 PR 이라 편향된 표본이다.** 리뷰와 CI 를 이미 통과했고, 최근 10건에는 릴리스·의존성·워크플로 PR 이 많다. 위험한 PR 을 받는 팀에서는 fail 이 더 나올 수 있다.
3. 표본이 30건(독립 약 25건)이고 저장소 3곳이다. Dockerfile 을 바꾼 PR 이 없어 이미지 위생 항목은 시험하지 못했다.
4. **`--root` 는 최신 `HEAD` 의 clone 이다.** PR 시점이 아니므로 파일 전체를 읽는 규칙(이미지·웹 설정)은 해당 PR 의 head 를 보지 않는다. 이번 표본에서는 이 규칙들이 전부 해당 없음이라 결과에 영향이 없었다. 또 `pr-check` 의 git 호출은 현재 폴더에서 일어나므로 `--root` 만으로는 다른 폴더의 저장소를 읽지 못한다(clone 폴더로 이동해 실행해야 했다).
5. pass 판정은 안전의 증거가 아니다. 미탐은 의존성 파일 규칙만 확인했고 나머지 pass 는 전수 검토하지 않았다.
6. 분류(참/오탐/불명확)는 한 사람(에이전트)이 diff 를 읽고 정했다. 두 번째 검토자는 없다.
7. 외부 팀 사용은 0곳이다. 이 문서는 #175 의 완료 기준(외부 팀 결과 1건)을 대신하지 않는다.
