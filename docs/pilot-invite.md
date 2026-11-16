# ARG 파일럿 초대장 (외부 팀용)

**초대 대상.** GitHub Actions 와 Docker 를 쓰는 Python 팀. 파일럿은 4주 이내, 최소 설정 30분.

## ARG 가 무엇을 점검하나
ARG(Agent Reliability Gate)는 PR 의 변경(diff)을 체크리스트로 점검해 `pass / warn / fail / not_ready` 로 알려 주는 도구다. 이번 파일럿에서는 **모델 호출 없이 규칙 항목만** 쓴다.
- 비밀값(키·토큰)이 diff 에 들어갔는지, 인증서 검증·권한을 푸는 패턴, 워크플로 `pull_request_target`, Dockerfile root 실행·`latest` 태그
- 소스를 바꿨는데 테스트가 없는지, 800줄 넘는 변경, 병합 충돌 표시
- 의존성·이미지가 바뀌었는데 취약점 스캔 비교 결과가 없는지(스캔은 선택, Trivy 가 있을 때)

점검하지 않는 것: 코드의 의미·로직 오류(LLM 항목은 미실행으로 표시), 런타임 동작. **통과가 안전을 뜻하지 않는다.** 알려진 오탐이 있다(예: 버전 올리기 PR 에 "테스트 없음" 경고). 자세한 것은 [pilot-rehearsal.md](pilot-rehearsal.md).

## 요청 사항
1. 대표 저장소 1~2곳에서 PR 에 `arg pr-check` 를 돌린다(차단 없이 보기만. 종료 코드로 CI 를 막지 않는다).
2. 2~4주 동안 결과가 나온 PR 마다 경고를 **맞음 / 오탐 / 모르겠음** 으로 표시한다(이슈 코멘트나 시트 한 줄이면 된다).
3. 설치에 걸린 시간, 막힌 곳, 이해하기 어려운 문구를 알려 준다.
4. 종료 시 30분 회고에 참여한다.

## 30분 설치 순서
Python 3.12 이상과 git 이 필요하다. 모델 API 키는 필요 없다.

1. (5분) ARG 저장소 접근 권한을 받아 clone 한다.
   ```bash
   git clone https://github.com/seokcode/agent-reliability-gate.git
   cd agent-reliability-gate && python -m venv .venv && source .venv/bin/activate
   pip install -e . --no-deps "pyyaml==6.0.3"
   ```
2. (5분) 팀 저장소에서 최근 PR 하나로 시험한다.
   ```bash
   cd <팀 저장소>
   arg pr-check --base <머지 커밋>^1 --head <머지 커밋> --root . --out pr.json --md pr.md
   ```
   종료 코드: `pass`/`warn` 0, `fail`/`not_ready` 1, 입력 오류 2.
3. (10분) 최근 병합 PR 10건을 같은 방식으로 돌리고 `arg gate-stats <json 폴더> --format json` 으로 집계한다.
4. (10분) `warn`/`fail` 항목을 열어 맞음·오탐을 표시한다. 필요하면 CI 에 `--diff`/`--base` 로 추가한다([quickstart-cli.md](quickstart-cli.md), [pr-checklist.md](pr-checklist.md)).

## 수집하는 데이터 / 수집하지 않는 데이터
| 수집하는 것(팀이 직접 전달) | 수집하지 않는 것 |
|---|---|
| `pr-check` 판정과 항목 상태(pass/warn/fail), 변경 파일 수·줄 수 | 소스 코드·diff 본문(서버로 보내지 않는다) |
| 경고의 항목 ID 와 팀이 붙인 맞음/오탐 표시 | 비밀값, 개인정보, 저장소 이름·사람 이름(익명화해서 받는다) |
| 설치 소요 시간, 막힌 지점, 의견 | 모델 호출 내용(규칙 모드는 호출 자체가 없다) |

ARG 는 규칙 모드에서 외부로 아무것도 보내지 않는다. 결과 JSON 은 팀 컴퓨터에만 있고, 공유할 항목은 팀이 골라서 보낸다. 결과 JSON 에는 변경 파일 경로와 경고가 난 줄의 발췌가 들어 있으니 **전달 전에 직접 확인**해야 한다.

## 중단하는 방법
- 언제든 이유 없이 중단할 수 있다. CI 에 넣었다면 해당 단계를 지우면 끝이다(`arg` 는 저장소에 아무것도 설치하지 않는다).
- 로컬 정리: `rm -rf agent-reliability-gate` (설치는 가상환경 안에만 있다).
- 이미 전달한 데이터의 삭제를 요청하면 받은 쪽에서 지운다.
