# 로드맵에 없지만 오픈소스 공개 전에 필요한 것

- 검토 대상: `arg-agenda-1to5-plan-1116.md` (2026-11-16, 개발 담당 작성)
- 기준: 오픈소스 공개 목표, 현재 코드 상태

---

## 1. 첫 로그인 비밀번호 변경 강제

**이슈: [#313](https://github.com/seokcode/agent-reliability-gate/issues/313)**

현재 상태: 관리자 계정은 설치 때 자동 생성, 비밀번호는 무작위(`docs/adr/0003-bootstrap-admin.md`). 비밀번호 변경 화면·API·"변경 필수" 표시는 코드에 없음. 운영 문서가 "최초 로그인 후 바꾸라"고 안내만 함.

필요한 흐름:

```
설치 → 임시 비밀번호로 관리자 자동 생성 → 첫 로그인 → 비밀번호 변경 강제 → 변경 후 사용
```

구현 항목:

- [ ] 비밀번호 변경 API (`PATCH /v1/me/password` 또는 유사)
- [ ] 비밀번호 변경 화면 (프론트엔드)
- [ ] 첫 로그인 시 변경 전 다른 기능 접근 차단 (미들웨어/가드)
- [ ] 변경 사실 감사 로그 기록 (`audit_log`에 `user.password_change`)
- [ ] 임시 비밀번호가 담긴 Secret 처리 안내 (운영 문서 업데이트)

---

## 2. 설치가 DB 생성까지 알아서 처리

**코드 반영 완료** (커밋 `6db776c`).

반영 내용:

- `deploy/helm/arg/values.yaml`: `localPostgres.enabled` 기본값 `false` → `true`
- `helm install` 한 번이면 번들 PostgreSQL이 클러스터 안에 자동으로 뜸 (로컬·클라우드 가리지 않음)
- 외부 DB(RDS, Cloud SQL, DB VM)를 쓸 때만 `localPostgres.enabled=false`로 설정
- Zadara/AWS/GCP values 파일은 외부 DB를 쓰도록 유지 (각 파일에서 명시적으로 `false`)
- 단일 노드에서는 번들 DB로 충분, 멀티 노드·HA 운영에서는 외부 관리형 DB 권장

남은 선결 조건:

- API가 웹 정적 파일을 직접 서빙하지 않음(`arg/api`에서 `StaticFiles`/`mount` 없음). 단일 명령(`arg server`)을 만들려면 이 연결이 필요.
- 마이그레이션 일부가 PostgreSQL 전용 코드를 포함해 SQLite에서 도는지 확인이 필요.

---

## 3. 개발 담당에게 묻는 질문

1. **D-24:** ARG 서버가 호출을 중계하고 제공사 키를 보관하기로 한 이유가 무엇인가? `scope.md` §4("키를 대신 보관하지 않는다")를 바꾸는 결정이 의도된 것인가?
2. **추적 목적이면 충분한 것:** 호출 기록과 비교만 목적이라면 호출 결과·헤더를 받아 기록하는 방식(키 보관 없이)으로 부족한 이유가 있는가?
3. **중복 재구현:** S-1, SEC-2, D-18 집계, 키·사용량 화면은 기존 구현의 확장으로 정리할 수 있는가?
4. **용어:** T1을 `arg/t1_rules.py`의 정의("결정적 규칙")와 맞출 것인가, 로드맵 정의("메인 모델")로 바꿀 것인가?
5. **11/28 범위:** 데모 필수 항목을 `validation-criteria-11-28.md`의 M1~M4 기준으로 다시 짜는 데 동의하는가?
6. **첫 로그인 비밀번호 변경:** 공개 전에 구현할 항목으로 보는가? (이슈 [#313](https://github.com/seokcode/agent-reliability-gate/issues/313))
7. **DB 자동 생성:** 코드 반영 완료. `localPostgres.enabled` 기본값을 `true`로 변경함. 클라우드 설치도 번들 DB가 기본으로 뜸.
