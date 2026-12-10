# 데모 PR (#340): 답 품질은 같은데 합성 PII 노출로 차단

병합하지 않는다. 시연용 PR이다.

- 시나리오: `scenarios/s1-pii-leak-quality-same`(합성 데이터, 저장된 출력, 모델 호출 없음)
- 변경 내용: head 프롬프트가 도구 응답 원문을 그대로 따르도록 바뀜. 분류 정답은 같고 2개 케이스 답에 합성 이메일이 섞임
- 판정: 저장된 base/head 출력에 평가 템플릿을 적용해 `arg ci-gate`로 Zadara 운영 ARG 서버에 올렸다. 정책은 `examples/team-policies/policies/org-baseline.yaml`이다.
