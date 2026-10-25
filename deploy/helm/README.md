# Helm 값 계약 (Planned)

ARG 가 차트에 요구하는 값·이름·Secret 키를 `values.example.yaml` 에 고정한다. **차트 템플릿은 우리 저장소 범위가 아니다**(인프라 저장소, 동석). 이 계약대로 만든 차트와 Zadara 배포는 아직 없으므로 지원 상태는 **Planned** 이다.

- 환경변수 이름은 코드와 같다: `arg/api/settings.py`, `arg/executors.py`(ARG_EVAL_IMAGE, ARG_K8S_NAMESPACE, ARG_API_INTERNAL_URL, ARG_EVAL_SERVICE_ACCOUNT), `arg/api/telemetry.py`(ARG_METRICS_TOKEN, OTEL_*).
- 비밀값(DB URL, 토큰 해시 파일, Job 토큰, metrics 토큰)은 Secret 이름과 키만 정한다. 값은 어디에도 쓰지 않는다.
- 마이그레이션은 서버 시작과 분리한다: 배포 hook 으로 `alembic upgrade head` 를 같은 API 이미지로 실행한다.
- 평가 Job 이미지는 digest 고정이 필수다(`@sha256:`). Job 은 DB 에 연결하지 않고 API 로 결과를 올린다.
- 한계: 단일 노드 non-HA 전제. 실제 Kubernetes 에서 Job 이 도는지는 이 PC 에서 확인하지 못했다(미확인).
