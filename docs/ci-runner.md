# CI 러너

2026-12-24 부터 모든 PR·시험 워크플로는 GitHub 호스티드 러너(`ubuntu-latest`)에서 돈다.

## 규칙
- **PR 로 시작되는 작업은 자체 러너(self-hosted)에서 돌리지 않는다.** 공개 저장소에서는 누구나 PR 을 열 수 있고, PR 은 워크플로가 실행하는 코드를 바꿀 수 있다. 자체 러너를 쓰면 그 코드가 우리 장비에서 돈다. `tests/test_public_repo.py` 가 이 규칙을 지킨다.
- fork PR 에는 비밀값이 가지 않는다. `arg-pr-eval` 은 fork PR 을 건너뛰고, `arg-pr-check` 는 규칙 항목만 돌리고 결과를 작업 요약에 남긴다. `pull_request_target` 은 쓰지 않는다.
- 쓰기 권한이 있는 워크플로의 외부 액션은 커밋 SHA 로 고정한다.
- 자체 러너가 필요한 곳은 배포(`publish-images.yml` 의 `deploy`)뿐이다. 태그·수동 실행에서만 시작되고 기본으로 꺼져 있다(`vars.ARG_DEPLOY_ENABLED`).
