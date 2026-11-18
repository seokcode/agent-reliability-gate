# PR 게이트용 실데이터 후보 (provisional)

`pr_gate_real_cases.jsonl` 은 공개 CI 실패 로그 데이터셋 **LogChunks** 에서 실패 구간만 뽑은 실제 로그 83건이다.

- 출처: LogChunks, Brandt et al., Zenodo 10.5281/zenodo.3632351 (MSR 2020). 라이선스 **CC BY 4.0**(출처 표기 시 재사용·재배포 가능). 이 파일들이 그 표기다.
- 가공: 실패 구간만 사용, 이메일·토큰 형태 문자열 가림(`arg.github_app.logs.mask`), 라벨 이름 `network_timeout` -> `network_error`(현재 체계). 재현: `scripts/build_pr_gate_real_cases.py`.
- **라벨은 잠정이다.** 라벨러 한 명(모델 보조)이 붙였고 사람이 확정하지 않았다. 신뢰도 `high` 로 표시된 건만 담았다. 서버 데이터셋으로 승인하기 전에 사람 검토가 필요하다(`docs/operations.md`).
- 분포(83건): test_failure 34, other 33, compile_error 12, network_error 3, missing_secret_or_config 1. 라벨이 5종뿐이고 치우쳐 있어 라벨별 정확도는 표본이 너무 작다(network_error 3건, missing_secret_or_config 1건).
- 로그가 Travis CI 시절의 것이라 GitHub Actions 로그와 형식이 다르다. 회사 내부 CI 의 분포와도 다르다.
- 합성 데이터(`data/ci/pr_gate_cases.jsonl`)를 대체하는 것이 목적이지만, 아직 워크플로·서버에는 연결하지 않았다.
