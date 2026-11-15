# `arg setup` — 사용할 모델과 키 설정 (쉬운 설명)

ARG 는 모델을 직접 부르지 않고 **모델 게이트웨이(LiteLLM)** 를 거쳐 부릅니다. 그래서 설정은 두 곳에 나뉩니다.

| 어디에 | 무엇을 | 누가 읽나 |
|---|---|---|
| **게이트웨이(LiteLLM)** | 제공사 키(`UPSTAGE_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` 등)와 모델 목록(`model_list`) | 게이트웨이 |
| **ARG `.env`** | 게이트웨이 접속(`ARG_GATEWAY_URL`, `ARG_GATEWAY_KEY`)과 판정 모델 선택(`ARG_JUDGE`, `ARG_CROSS_JUDGE`) | ARG |

`arg setup` 은 이 두 곳을 정하는 것을 도와줍니다. **모델을 호출하지 않으므로 비용이 들지 않습니다.**

## 무엇을 묻고 무엇을 추천하나

1. **어떤 제공사의 모델을 쓰시겠습니까?** (upstage, openai, anthropic, google 중 여러 개)
2. 고른 제공사 안에서 **우리가 검증한 모델**(`arg judges` 표)을 근거로 추천합니다.
   - **메인 판정**: 정확도 → 형식 성공률 → 반복 일치 → 비용 순으로 가장 나은 모델(보통 `solar-pro4`).
   - **교차 판정**: **검증된 모델 우선**으로 추천합니다. 교차 판정 '역할'을 측정한 결과(`reports/20`) 지금은 **`gpt-6-luna`(OpenAI)**가 오판 포착률 49.3%, 갈림 정밀도 44.2%로 가장 낫습니다. OpenAI 를 쓰지 않으면 `claude-haiku-5-5`(36.5%/18.1%)나 `solar-mini4`(33.8%/19.7%)를 안내하되 성능이 낮고(같은 제공사면 독립성도 약함) 그 수치를 함께 경고합니다.
   - 고른 제공사가 하나뿐이면(예: Upstage 만) 같은 제공사의 **저렴한 모델**(예: `solar-mini4`)을 제안하고 독립성이 약하다는 안내를 함께 보여 줍니다. OpenAI 를 추가하면 `gpt-6-luna` 를 추천합니다. 다른 검증 모델이 없으면(예: Anthropic 만) 교차 판정을 끄는 구성을 제안합니다.
   - 정확도가 너무 낮은 모델(`gpt-5-nano`, 21.2%)은 추천하지 않습니다.
3. **검증하지 않은 모델**을 직접 고르면 막지 않고 "검증 이력 없음" 경고만 보여 줍니다.

## 사용법

```bash
# 계획만 보기(아무 파일도 쓰지 않는다. 기본 동작)
arg setup --providers upstage,openai
arg setup --providers upstage,openai --main solar-pro4 --cross gpt-6-luna --print

# ARG .env 에 기록(기존 파일은 .env.bak 로 백업, 다른 줄은 그대로 둔다)
arg setup --providers upstage,openai --write

# 게이트웨이에 넣을 model_list 조각 보기(키 값은 없고 os.environ/<이름> 으로만 가리킨다)
arg setup --providers upstage,openai --print-gateway-config

# 게이트웨이 연결과 모델 목록만 점검(모델 호출 없음)
arg setup --providers upstage,openai --check

# 질문하며 정하기(터미널에서만; 키 입력은 화면에 표시되지 않는다)
arg setup --interactive
```

`--write` 가 쓰는 값은 `ARG_` 로 시작하는 이름뿐입니다: `ARG_GATEWAY_URL`, `ARG_JUDGE`, `ARG_CROSS_JUDGE`, 그리고 **현재 환경변수에 `ARG_GATEWAY_KEY` 가 있을 때만** `ARG_GATEWAY_KEY`. 쓴 뒤에는 `arg run` 의 `--judge`/`--cross-judge` 기본값이 이 값을 따릅니다(옵션을 직접 주면 옵션이 이깁니다).

## 키는 어디에 들어가나 — 왜 ARG 가 제공사 키를 직접 받지 않나

- 제공사 키는 **게이트웨이가 읽는 환경변수**에 둡니다. ARG 는 제공사 키를 읽지 않습니다(ARG `.env` 는 `ARG_`·`LITELLM_`·`LANGFUSE_` 이름만 읽습니다). 이유는 두 가지입니다. 키가 ARG 쪽 로그·결과 파일·PR 코멘트로 새어 나갈 길을 처음부터 없애고, 모델을 바꿔도 ARG 코드는 그대로이기 때문입니다.
- `arg setup` 은 **키를 인자로 받는 옵션을 만들지 않았습니다.** 인자로 주면 셸 기록에 남기 때문입니다. 대화형에서는 `getpass`(화면에 표시 안 됨)로만 받고, 비대화형에서는 **이미 설정된 환경변수**만 봅니다.
- 화면과 로그에는 키 값이 나오지 않습니다. 보여 주는 것은 `설정됨 (N자)` 또는 `없음` 뿐입니다(테스트로 보장).
- `--write-keys --gateway-env <경로>` 를 **명시적으로** 주면, 현재 환경변수에 있는 제공사 키를 게이트웨이용 env 파일에 씁니다. 안전장치: 사용자 **홈 안의 경로만** 허용(홈 밖은 거부), 파일 권한 0600(윈도에서는 OS 한계로 적용이 제한될 수 있음), 기존 파일은 백업, git 추적 대상이면 경고, 값은 출력하지 않음. 쓰고 싶지 않으면 안내만 보고 직접 넣으면 됩니다.

## 같은 제공사 경고

메인과 교차가 모두 같은 회사의 모델이면 서로의 오류를 놓치기 쉽습니다(`docs/judges.md`). 기본 구성(`solar-pro4` + `gpt-6-luna`)은 제공사가 서로 달라 이 경고가 나오지 않고, 같은 제공사 조합(예: `solar-pro4` + `solar-mini4`)은 **경고**가 나옵니다. 막지는 않습니다. 독립성을 높이려면 제공사를 하나 더 추가하세요(예: `--providers upstage,openai`).

## 보안 주의

- `.env` 는 `.gitignore` 대상이어야 합니다. 이미 git 이 추적 중이면 경고가 나옵니다.
- 사용자 홈 밖의 `.env` 를 고르면 경고가 나옵니다(공용 위치에서는 키가 다른 사람에게 보일 수 있음).
- `--check` 는 게이트웨이의 `/health/liveliness` 와 `/v1/models` 만 조회합니다(키는 `Authorization` 헤더로만 쓰고 출력하지 않음). 외부로 키를 보내지 않습니다.
- 모델 ID 와 단가는 우리가 측정한 값/가격표 값입니다. 게이트웨이 설정 조각에 "확인 필요"로 표시하니 제공사 문서로 확인하세요.

## 한계와 후속 과제

- **웹 콘솔에 설정 화면은 없습니다.** 서버에 제공사 키를 저장하려면 암호화·접근 통제·감사 기록 같은 별도의 보안 설계가 필요해서 이번에는 만들지 않았습니다(후속 과제).
- 추천은 우리가 측정한 6개 모델(`arg judges`)과 어려운 경계 33건 기준의 참고용입니다. 교차 판정 **역할**로 검증한 것은 일부뿐입니다.
- 제공사별 LiteLLM 모델 ID(`openai/…`, `anthropic/…`, Upstage 는 OpenAI 호환 엔드포인트)는 일반적인 형식을 따른 것이며 실제 호출로 확인하지 않았습니다.
- `google` 제공사는 검증한 모델이 없어 기본 구성을 제안하고 경고합니다.
