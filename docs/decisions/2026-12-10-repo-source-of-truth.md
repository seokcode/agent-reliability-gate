# 결정: 이 저장소 `main`을 상태 기준으로 삼고, 인프라 인계 브랜치와 프로토타입은 태그로만 보관한다 (2026-12-10)

## 배경

#342: 인계용 브랜치 `codex/arg-e2e`의 README와 `docs/deployment-environments.md`는 "ARG Web/API·Helm chart·제품 이미지 없음"이라고 썼다. `main` README는 Helm 차트 `deploy/helm/arg`로 Zadara 단일 노드 K3s에 배포해 검증했다고 쓴다. 두 서술이 같은 저장소(`seokcode/agent-reliability-gate`) 안에서 충돌했다.

## 결정

- **기준(source of truth)은 이 저장소의 `main`이다.** 배포·검증 상태는 `main`의 README와 `docs/cloud/zadara.md`를 따른다.
- `codex/arg-e2e`(`d909a0c`)와 `codex/arg-reconcile`(`2358a0b`)는 2026-10-26 무렵 기준에서 갈라진 문서 브랜치다. `main`에 병합하지 않았고 원격에서 삭제했다. 삭제 전에 태그를 만들었다.
  - `archive/codex-arg-e2e` → `d909a0c`
  - `archive/codex-arg-reconcile` → `2358a0b`
- `prototype/arg-api-web-20261208`(`f725eee`, 원격에 없던 로컬 브랜치)은 병합하지 않고 `archive/prototype-arg-api-web-20261208` 태그로만 보관한다.

## 병합하지 않은 이유

- 문서 브랜치: `main`에서 이미 삭제한 문서(`docs/server-access.md`, `docs/database-access.md`, `docs/ghcr-publishing.md`, `arg-product-impl-plan-1025.md`)를 수정하고 있어 병합하면 되살아난다. README는 내용 충돌이 난다.
- 프로토타입: `arg_api/`·`web/`·`deploy/helm/arg-api`·`deploy/helm/arg-db`는 `main`의 `arg/`·`frontend/`·`deploy/helm/arg`와 같은 기능을 하는 별도 코드다. `pyproject.toml`, `alembic.ini`, `tests/conftest.py` 등 5개 파일이 add/add 충돌한다.

충돌 목록은 `git merge-tree --write-tree main <branch>`로 확인했다.

## 결과

- 낡은 "제품 배포 미완료" 서술은 보관 태그 안에만 남는다. 다른 저장소에서 따로 정정할 문서는 없다.
- 태그는 아직 작업자 PC의 로컬에만 있다. 원격 보관이 필요하면 `git push origin 'refs/tags/archive/*'`로 올린다.
- 복구: `git switch -c <이름> archive/<태그>`.

## 아직 확인하지 않은 항목

- 비공개 인프라 현황 시트와 `docs/cloud/zadara.md`의 접속·상태 서술 비교: 미확인. Zadara 실상태 점검(#351)에서 함께 본다.
