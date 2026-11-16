# 신뢰도 신호 데모 — 타 도구 결과에 ARG 정책 층을 적용 (#184)

질문: ARG 의 "모르면 막기"(`not_ready`)가 다른 도구가 낸 결과에 붙었을 때, 도구 자신의 보고와 무엇이 다른가. 입력은 SARIF 다(Semgrep 1.185.0 이 실제로 만든 파일). promptfoo 결과는 만들지 않았다(`promptfoo` 미설치, 설치에 네트워크가 필요해 이 데모 범위에서 제외). 따라서 이 문서는 promptfoo 에 대해 아무것도 주장하지 않는다.

## 결과
같은 head 입력(규칙 파일 경로가 틀려 규칙을 하나도 못 읽은 스캔)에 대해:

| 확인 대상 | 도구 자신의 보고 | ARG(`arg sarif-compare`) |
|---|---|---|
| Semgrep 프로세스 | 터미널에 `[ERROR] unable to find a config ...`, **종료 코드 7**. 도구는 이미 경고한다 | (프로세스는 보지 않는다) |
| 같은 실행이 만든 SARIF 파일 | `invocations[0].executionSuccessful: true`, `results: []`. 파일만 보면 "깨끗한 스캔"이다. 오류는 `toolExecutionNotifications`(level=error)에만 있다 | **`not_ready`**(종료 코드 1). 사유: 도구가 실행 오류를 알렸다 |
| 같은 SARIF 가 중간에 잘렸다 | (도구가 만든 파일이 아니라 전송·저장 중 손상) | 종료 코드 2, "보고서를 읽을 수 없다". pass 로 취급하지 않는다 |
| `executionSuccessful: false` 이거나 `results` 키가 없는 SARIF | (실제 도구로 재현하지 못함: 합성 fixture 로만 검증) | `not_ready` |

### 이 데모가 말해 주는 것과 아닌 것
- **Semgrep 은 이 문제를 알린다(종료 코드 7).** "타 도구는 모른다"는 주장은 하지 않는다. 차별점 문구에서 이 주장은 쓰지 않는다.
- 차이는 **신호가 어디에 있는가**다. 종료 코드는 CI 스텝 안에서만 의미가 있고 SARIF 파일에는 남지 않는다. 파일은 `executionSuccessful: true` 로 "성공"이라고 말한다. SARIF 를 업로드·보관하다 나중에 읽는 소비자(예: 스캔이 실패해도 업로드를 계속하려고 `|| true` 를 쓴 파이프라인)는 이 파일만 받는다. ARG 는 **파일만으로** `not_ready` 를 낸다.
- 위 "소비자가 파일만 받는다"는 시나리오는 일반적인 CI 패턴에 대한 설명이며, 특정 서비스(GitHub 코드 스캐닝 등)가 이 파일을 어떻게 처리하는지는 이 데모에서 확인하지 않았다.
- ARG 는 SARIF 의 `executionSuccessful` 만 믿지 않는다. 위 사례처럼 그 값이 `true` 인 채로 오류가 알림으로만 남는 경우가 실제로 있어, level=error 알림도 차단 사유로 본다(`arg/sarif.py`). 단 Semgrep 이 일부 파일 파싱 오류를 level=error 로 알리는 경우에도 `not_ready` 가 되므로, 그 경우는 잡음일 수 있다(`--allow-drift` 로도 풀리지 않는다. 알려진 보수적 선택).

## 재현
```bash
python3 -m venv /tmp/sgvenv && /tmp/sgvenv/bin/pip install semgrep     # 1.185.0 로 확인
git worktree add --detach /tmp/wt_head HEAD
R=$PWD/docs/examples/semgrep-demo-rules.yml
cd /tmp/wt_head

# 정상 스캔(base 역할)과 규칙 경로가 틀린 스캔(head 역할)
/tmp/sgvenv/bin/semgrep scan --config $R --sarif --output /tmp/good.sarif --metrics off --disable-version-check --quiet arg; echo "good exit=$?"   # 0
/tmp/sgvenv/bin/semgrep scan --config /nonexistent.yml --sarif --output /tmp/bad.sarif --metrics off --disable-version-check arg; echo "bad exit=$?" # [ERROR] ... / 7

# 파일 자체는 성공으로 보인다
python3 -c "import json;r=json.load(open('/tmp/bad.sarif'))['runs'][0];print(r['invocations'][0]['executionSuccessful'],len(r['results']))"  # True 0

# ARG 판정
cd -; arg sarif-compare /tmp/good.sarif /tmp/bad.sarif; echo "ARG exit=$?"      # NOT READY / 1
head -c 600 /tmp/good.sarif > /tmp/trunc.sarif
arg sarif-compare /tmp/good.sarif /tmp/trunc.sarif; echo "ARG exit=$?"          # 보고서를 읽을 수 없다 / 2
```
네트워크 없이 같은 모양을 확인하려면 저장소 fixture 를 쓴다: `arg sarif-compare tests/fixtures/sarif/semgrep_base.json tests/fixtures/sarif/semgrep_head_bad_config.json`(`not_ready`). 테스트: `tests/test_sarif.py::test_error_notification_with_successful_flag_is_not_ready`.

## 한계
- 사례 1건(Semgrep, 규칙 로드 실패)이다. CodeQL 등 다른 도구의 실패 모양은 확인하지 않았다.
- 도구 종료 코드까지 함께 보는 CI 에서는 이 데모의 차이가 사라진다. 이 층의 가치는 "파일만 남는 경로"에서 생긴다.
