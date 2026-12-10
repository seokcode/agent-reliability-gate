# 데모 PR (#340): 정상 대조군: 문서만 바뀜

병합하지 않는다. 시연용 PR이다.

- 시나리오: `scenarios/s6-docs-only-normal`(합성 데이터, 저장된 출력, 모델 호출 없음)
- 변경 내용: head 는 프롬프트 파일의 주석만 바뀜. 출력·도구 호출·비용 같음
- 판정: 저장된 base/head 출력에 평가 템플릿을 적용해 `arg ci-gate`로 Zadara 운영 ARG 서버에 올렸다. 정책은 `examples/team-policies/policies/org-baseline.yaml`이다.
