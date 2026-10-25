# ARG Web (React + TypeScript + Vite PWA)

ARG 의 자체 프런트엔드입니다. 브라우저는 **ARG API 만** 호출하며 LiteLLM·Langfuse·DB 주소와 키는 서버 쪽에만 있습니다.

## 두 가지 모드
| 모드 | 조건 | 내용 |
|---|---|---|
| API 모드 | 빌드 시 `VITE_ARG_API_URL` 설정 | 프로젝트 선택, 비교와 release 결정 배지(통과/경고/실패/판정 불가), 데이터셋·정책 승인, 실행 상태(취소·재시도), 사람 검토 큐 |
| 정적 데모 | `VITE_ARG_API_URL` 없음 | `/data/*.json` 의 비교 결과를 읽어 보여 줍니다(오프라인 시연용) |

API 토큰은 개발 편의로 `sessionStorage` 에만 저장되며 탭을 닫으면 사라집니다(운영 로그인 OIDC 는 미구현). 서비스 워커는 `/v1/*` 같은 API 경로를 캐시하거나 가로채지 않고, 정적 데모의 `/data/*` 만 NetworkFirst 로 캐시합니다.

## 명령
```bash
npm ci
npm run dev                                                     # 개발 서버(서비스 워커 꺼짐)
npm test                                                        # vitest (현재 15개)
VITE_ARG_API_URL=http://127.0.0.1:18000 npm run build          # API 모드 빌드(주소는 빌드 시점에 고정)
npm run preview                                                 # PWA 확인은 빌드 후 preview 로 한다
```
컨테이너 이미지는 `deploy/docker/Dockerfile.web` 을 쓰며, 환경별 API 주소마다 이미지를 따로 빌드합니다.

## 한계
브라우저에서의 수동 확인은 로컬 API 한 가지 경우에 대해서만 했고, 설치 가능성(Lighthouse)은 다시 측정하지 않았습니다.
