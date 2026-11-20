# PR 게이트용 실데이터 후보 (provisional)

`pr_gate_real_cases.jsonl` 은 공개 CI 실패 로그 데이터셋 **LogChunks** 에서 실패 구간만 뽑은 실제 로그 83건이다.

- 출처: LogChunks, Brandt et al., Zenodo 10.5281/zenodo.3632351 (MSR 2020). 라이선스 **CC BY 4.0**(출처 표기 시 재사용·재배포 가능). 이 파일들이 그 표기다.
- 가공: 실패 구간만 사용, 이메일·토큰 형태 문자열 가림(`arg.github_app.logs.mask`), 라벨 이름 `network_timeout` -> `network_error`(현재 체계). 재현: `scripts/build_pr_gate_real_cases.py`.
- **라벨은 잠정이다.** 라벨러 한 명(모델 보조)이 붙였고 사람이 확정하지 않았다. 신뢰도 `high` 로 표시된 건만 담았다. 서버 데이터셋으로 승인하기 전에 사람 검토가 필요하다(`docs/operations.md`).
- 분포(83건): test_failure 34, other 33, compile_error 12, network_error 3, missing_secret_or_config 1. 라벨이 5종뿐이고 치우쳐 있어 라벨별 정확도는 표본이 너무 작다(network_error 3건, missing_secret_or_config 1건).
- 로그가 Travis CI 시절의 것이라 GitHub Actions 로그와 형식이 다르다. 회사 내부 CI 의 분포와도 다르다.
- 합성 데이터(`data/ci/pr_gate_cases.jsonl`)를 대체하는 것이 목적이지만, 아직 워크플로·서버에는 연결하지 않았다.

## 게이트 세트 (`gate/cases.jsonl`, 50건)
CI 게이트가 평가하는 프롬프트(`data/ci/prompts/ci_full.txt`)는 라벨 8개 중에서만 고른다(`other`·`unspecified_failure` 등은 고르지 못한다). 그래서 위 83건에서 이 8개에 해당하는 건만 골라 프롬프트가 쓰는 라벨 이름으로 맞춘 것이 게이트 세트다(`other` 33건 제외, `network_error` -> `network_timeout`). 재현: `scripts/build_pr_gate_real_cases.py`.

| 라벨 | 건수 |
|---|---:|
| test_failure | 34 |
| compile_error | 12 |
| network_timeout | 3 |
| missing_secret_or_config | 1 |
| dependency_conflict, image_pull_error, oom_killed, permission_denied | **0건** |

- **8개 라벨 중 4개는 실제 로그가 0건이고 2개는 3건 이하다.** 이 세트로는 `test_failure` 와 `compile_error` 구분의 회귀만 의미 있게 잰다. 나머지 라벨을 건드리는 프롬프트 변경은 이 세트로 감지할 수 없다(합성 세트는 8라벨을 6건씩 가졌지만 합성이었다).
- 라벨은 잠정(한 명, 사람 확정 아님)이다. 서버 데이터셋으로 승인하기 전에 사람이 확정해야 한다.
- 이 세트는 아직 워크플로에 연결하지 않았다(`docs/operations.md` 의 전환 절차 참고).
