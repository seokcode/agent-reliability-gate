"""평가 실행기 인터페이스(구현은 arg/executors.py: LocalExecutor, KubernetesExecutor).

API 는 실행 레코드를 만들고 이 인터페이스로 평가를 넘기며, HTTP 요청 worker 에 장시간 묶지 않는다.
DeepEval 은 상시 서버가 아니라 CI 또는 일회성 실행(Job)에서만 돈다. Job 은 DB 에 직접 연결하지 않고 결과를 API 로만 올린다.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class RunRequest:
    run_id: str
    project_slug: str
    ref: str
    model: str
    prompt_id: str
    repeats: int
    judge: str | None
    dataset_name: str
    dataset_version: str
    dataset_digest: str
    dataset_source_uri: str | None
    dataset_id: str | None = None      # source_uri 가 없으면 Job 이 ARG API 의 export.jsonl 로 아이템을 읽는다
    prompt_source: str | None = None   # "registry" 면 prompt_id(name@vN)의 본문을 Job 이 ARG API 의 프롬프트 저장소에서 읽는다. 없으면 프롬프트 파일 이름
    cross_judge: str | None = None     # 웹 설정(llm_model_roles)에서 지정한 교차 판정 모델. 없으면 Helm 값(ARG_EVAL_CROSS_JUDGE)을 쓴다


class Executor(Protocol):
    name: str

    def submit(self, req: RunRequest) -> str:
        """실행을 시작하고 job 이름(추적용 ID)을 돌려준다."""

    def cancel(self, job_name: str) -> bool: ...

    def status(self, job_name: str) -> str:
        """'running' | 'succeeded' | 'failed' | 'unknown'. 프로세스·Job 수준의 종료 상태이며 평가 결과의 성공 여부와는 다르다."""


class NoopExecutor:
    """아무것도 실행하지 않는다(실행 레코드는 queued 로 남는다). 외부 CI 가 결과를 직접 올리는 구성이나 테스트용."""
    name = "noop"

    def submit(self, req: RunRequest) -> str:
        return f"noop-{req.run_id}"

    def cancel(self, job_name: str) -> bool:
        return True

    def status(self, job_name: str) -> str:
        return "unknown"
