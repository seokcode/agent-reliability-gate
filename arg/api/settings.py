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
    executor: str = "noop"                  # ARG_EXECUTOR: noop | local | k8s
    run_timeout_seconds: int = 3600         # ARG_RUN_TIMEOUT_SECONDS: running 이 이 시간을 넘으면 timed_out

    @staticmethod
    def from_env() -> "Settings":
        origins = tuple(o.strip() for o in os.environ.get("ARG_CORS_ORIGINS", "").split(",") if o.strip())
        return Settings(
            tokens_file=os.environ.get("ARG_API_TOKENS_FILE") or None,
            allow_dev_token=os.environ.get("ARG_ALLOW_DEV_TOKEN") == "1",
            dev_token=os.environ.get("ARG_DEV_TOKEN") or None,
            cors_origins=origins,
            executor=os.environ.get("ARG_EXECUTOR", "noop"),
            run_timeout_seconds=int(os.environ.get("ARG_RUN_TIMEOUT_SECONDS", "3600")),
        )
