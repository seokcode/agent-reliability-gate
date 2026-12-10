"""API 설정. 모두 환경변수에서 읽고, 비밀값(토큰 파일 경로·DB URL)은 코드·로그에 쓰지 않는다."""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    tokens_file: str | None = None          # ARG_API_TOKENS_FILE: JSON {sha256(token): {"subject", "platform_admin"}}
    allow_dev_token: bool = False           # ARG_ALLOW_DEV_TOKEN=1 일 때만 ARG_DEV_TOKEN 을 받는다(로컬 개발 전용)
    dev_token: str | None = None            # ARG_DEV_TOKEN
    cors_origins: tuple[str, ...] = ()      # ARG_CORS_ORIGINS(쉼표 구분). 같은 출처 배포면 비워 둔다
    public_origin: str = ""                 # ARG_PUBLIC_ORIGIN: 쿠키 CSRF Origin 검사 기준(예: https://arg.example.com)
    session_ttl_seconds: int = 43200        # ARG_SESSION_TTL_SECONDS: 세션 절대 만료(기본 12h)
    insecure_cookies: bool = False          # ARG_INSECURE_COOKIES=1: localhost HTTP 개발용. 운영 금지(Secure 해제)
    executor: str = "noop"                  # ARG_EXECUTOR: noop | local | k8s
    run_timeout_seconds: int = 3600         # ARG_RUN_TIMEOUT_SECONDS: running 이 이 시간을 넘으면 timed_out
    prometheus_url: str = ""                # ARG_PROMETHEUS_URL: 관측 프록시(#96)가 질의할 Prometheus(비면 관측 비활성)
    login_max_failures: int = 10            # ARG_LOGIN_MAX_FAILURES: 윈도우 내 허용 로그인 실패 횟수(0이면 제한 비활성)
    login_window_seconds: int = 300         # ARG_LOGIN_WINDOW_SECONDS: 로그인 실패 카운트 윈도우(기본 5분)
    notify_worker: bool = False             # ARG_NOTIFY_WORKER: 알림 outbox 전송 스레드(#323). 환경에서 읽을 때는 기본 켜짐, 0 이면 끔

    @staticmethod
    def from_env() -> "Settings":
        origins = tuple(o.strip() for o in os.environ.get("ARG_CORS_ORIGINS", "").split(",") if o.strip())
        return Settings(
            tokens_file=os.environ.get("ARG_API_TOKENS_FILE") or None,
            allow_dev_token=os.environ.get("ARG_ALLOW_DEV_TOKEN") == "1",
            dev_token=os.environ.get("ARG_DEV_TOKEN") or None,
            cors_origins=origins,
            public_origin=os.environ.get("ARG_PUBLIC_ORIGIN", "").rstrip("/"),
            session_ttl_seconds=int(os.environ.get("ARG_SESSION_TTL_SECONDS", "43200")),
            insecure_cookies=os.environ.get("ARG_INSECURE_COOKIES") == "1",
            executor=os.environ.get("ARG_EXECUTOR", "noop"),
            run_timeout_seconds=int(os.environ.get("ARG_RUN_TIMEOUT_SECONDS", "3600")),
            prometheus_url=os.environ.get("ARG_PROMETHEUS_URL", "").rstrip("/"),
            login_max_failures=int(os.environ.get("ARG_LOGIN_MAX_FAILURES", "10")),
            login_window_seconds=int(os.environ.get("ARG_LOGIN_WINDOW_SECONDS", "300")),
            notify_worker=os.environ.get("ARG_NOTIFY_WORKER", "1") != "0",
        )
