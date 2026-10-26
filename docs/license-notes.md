# License and third-party notes (checklist, not legal advice)

- This repository has **no LICENSE file on purpose**: the license decision (Apache-2.0 is the current recommendation) awaits ownership and license review. Do not add one without that decision.
- Python dependencies are pinned in `requirements.lock` (97 packages) and `pyproject.toml`. A license scan and an SBOM were **not** produced yet. To do before publishing: generate an SBOM (for example CycloneDX), scan licenses, add a NOTICE file if required.
- Frontend dependencies are pinned in `frontend/package-lock.json`; the same scan/SBOM to-do applies.
- Container base images (`python:3.12-slim`, `postgres:17`, `node:24-slim`, `nginxinc/nginx-unprivileged`) carry their own licenses. (PostgreSQL 17 matches the version verified in deployment.)
- Synthetic evaluation cases under `data/ci/` are team-made. External datasets (for example LogChunks, CC BY 4.0) must stay out of git (`data/external/` is ignored) and need attribution when used.
- The evaluation, model-gateway, and tracing adapters integrate separately-installed upstream components. Their licenses (per pinned version) must be reviewed before public release — this is the subject of #6.

## Apache-2.0 호환성 점검 (#6)

> **인벤토리(자동 생성)**: Python 핀 96개와 npm 519개의 라이선스는 [license-inventory.md](license-inventory.md) 에 있다(`python scripts/license_inventory.py`). 2026-10-26 기준 기계 분류에서 GPL/AGPL/SSPL/비상업은 **0개**, 약한 copyleft(LGPL·MPL) 18개, 불명 0개(CC-BY-4.0 데이터 1개는 저작자 표시 대상). 컨테이너 이미지·선택 구성요소는 범위 밖이므로 위 go/no-go 체크리스트의 나머지 항목은 여전히 열려 있다.


**호환성 우려**
- **LGPL-3.0 (`psycopg`):** 동적 링크로 쓰면 보통 호환되나, 실제 패키징(wheel / 컨테이너 이미지 / vendoring) 기준으로 확인해야 한다.
- **미검토 의존성:** 아래 확인된 건 97개 Python 핀 중 일부뿐이다. 나머지와 `frontend/package-lock.json` 의 모든 npm 패키지는 미검토다. 거기서 GPL/AGPL/SSPL/비상업 라이선스가 나오면 **블로커**다.

확인된 주요 핀(2026-10-26): litellm MIT, fastapi MIT, sqlalchemy MIT, pydantic MIT, alembic MIT, uvicorn BSD-3, deepeval Apache-2.0, langfuse MIT, psycopg LGPL-3.0.

**LICENSE 커밋 전 go/no-go 체크리스트**
- [ ] 97개 Python 핀 + 모든 npm 항목의 라이선스 인벤토리 생성
- [ ] 인벤토리에 GPL/AGPL/SSPL/비상업 라이선스 없음
- [ ] `psycopg` 링크·패키징 방식 문서화·확인
- [ ] LGPL 구성요소별 의무사항 기록
- [ ] NOTICE 내용 확정
- [ ] 인벤토리 리뷰 후 결정을 이 문서에 기록

**하나라도 미체크이거나 예상 못 한 copyleft 가 나오면 no-go.**

**SBOM·귀속(attribution)**
- Python lock 과 `package-lock.json` 에서 SBOM(CycloneDX 또는 SPDX) 생성, 릴리스에 첨부.
- Apache-2.0 §4: 재배포자는 상위 NOTICE 를 전달해야 한다(deepeval 의 NOTICE 유무 확인).
- MIT·BSD-3: 배포물에 저작권·라이선스 고지 유지. BSD-3 은 기여자명 홍보 사용 금지.
- 각 의존성의 저작권·라이선스 전문을 담은 third-party licenses 파일을 두고, 릴리스 시점에 NOTICE 작성.

> 참고용 점검 목록이며 법률 자문이 아니다. 최종 결정은 소유권·법무 검토 후.
