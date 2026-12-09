---
name: arg-adoption-panel
description: 가상의 도입 팀 여러 개가 ARG 문서만 보고 자기 정책·평가 템플릿을 쓰고, 실제 사건을 근거로 만든 시나리오 PR 을 ARG 로 판정받게 한다(2차 기술검증 피드백 1). 패널 실행은 서브에이전트 비용이 들므로 사용자 승인 후에만 돌린다.
---

# ARG 도입 팀 패널

방식 출처: founder-skill(https://github.com/Jakeschincariol/founder-skill, MIT)의 founder-consumer 패널 방식. 코드는 옮기지 않고 새로 작성했다(`tools/adoption_panel/panel.py`).

## 먼저 말할 한계
시뮬레이션 팀은 실제 팀이 아니다. 외부 실사용 0곳이라는 사실은 바뀌지 않는다. 모델은 문서에 우호적으로 기우는 경향이 있어 '도입 가능' 비율은 상한으로 읽는다. 협력 팀 저장소 한 곳에 observe 로 적용하는 것을 대신하지 못한다.

## 비용
- ARG 판정: 모델 호출 0건(시나리오의 저장된 출력 사용).
- 서브에이전트: 팀 수만큼(재시도 포함 최대 2배). **실행 전에 팀 수를 정해 사용자 승인을 받는다**(제안: 빠른 실행 8팀).

## 절차
1. `python tools/adoption_panel/panel.py init --teams tools/adoption_panel/teams.example.json --n 8 --seed 20261209 --out panel`
2. `python tools/adoption_panel/panel.py prompts --out panel` — 묶음(10팀)별 지시문 파일 목록이 나온다.
3. 묶음마다 **메시지 하나에** 팀 수만큼 서브에이전트 호출을 넣는다(`subagent_type: general-purpose`, `prompt: "<지시문 경로>를 읽고 그대로 따른다"`). 묶음이 끝나야 다음 묶음.
4. `python tools/adoption_panel/panel.py check --out panel` — 빠지거나 형식이 틀린 팀만 한 번 더 돌린다. 두 번 실패한 팀은 제외하고 결과에 센다. **진행자가 팀 대신 파일을 쓰지 않는다**(답 파일의 `author` 가 팀 id 여야 한다).
5. `python tools/adoption_panel/panel.py run --out panel` — ARG 코드가 팀 정책을 검증하고 시나리오마다 실제 결정을 낸다.
6. `python tools/adoption_panel/panel.py tally --out panel` — `panel/results.md`·`results.json`. 맨 위에 한계 문단이 들어간다.
7. 요약을 `docs/measurements/<날짜>-adoption-panel.md` 로 옮긴다(분모, 시드, 커밋, 서브에이전트 모델 이름 병기). `panel/` 은 커밋하지 않는다.


## 갱신(2026-12-09): 모델 혼합·뉴스 시나리오·API 모델 팀
- `init` 은 카드마다 회사(합성), 모델(30팀 이상이면 opus 3·haiku 6·나머지 sonnet), 시나리오 3개를 배정한다. 팀은 `panel/scenarios_public/<id>.md`(expected 없음)만 읽는다.
- 시나리오 풀을 바꾸려면 `panel.py reassign --from-team N --pool s9,s10,...`.
- Claude 외 모델 팀: `panel.py add-api --spec openai:gpt-6-luna=6,upstage:solar-pro4=6 --pool ...` 후 `python tools/adoption_panel/api_runner.py --out panel --env-file <.env> [--limit-per-provider 1]`. 호출 전에 `--dry-run` 으로 크기를 본다. 키 값은 출력하지 않는다. 키가 만료되면 해당 제공자 팀은 제외되고 결과에 명시한다.
- 예제 정책을 읽는 팀은 그 정책의 영향을 받는다. 독립성이 필요하면 지시문에서 예제 정책 폴더를 제외한다.

## 갱신(2026-12-10): 3차 실행에서 배운 것
- 지시문에 "기대 판정은 승인을 가정한 값"을 명시한다(2차 불일치의 주원인이었다). `panel.py prompts` 가 이 문장을 넣는다.
- 경로로 `inherit` 하는 팀 정책은 팀 폴더에서 그대로 읽어야 상대 경로가 맞다. `panel.py run` 이 그렇게 처리한다(복사해서 돌리면 전부 검증 오류로 잡혀 일치율이 낮게 나온다).
- 일치율은 `panel.py tally` 를 `run` 뒤에 다시 돌려 확인한다. 검증 오류가 많으면 먼저 오류 문구를 묶어 원인(도구 결함인지 팀 오류인지)을 가른다.
- 사용량 제한(429)으로 서브에이전트가 중단되면 `SendMessage` 로 같은 에이전트에 이어서 끝내게 한다. 새로 시작하지 않는다.
- 서브에이전트 모델 표본이 매번 달라 라운드끼리 일치율을 직접 비교하지 않는다. Claude 계열의 높은 일치는 문서에 우호적인 경향의 상한으로 읽는다.
