"""처리 기록 저장소. 인터페이스는 같고 구현이 둘이다: MemoryStore(시험·로컬), SqlStore(DB, 마이그레이션 0017).

저장하는 것: 처리한 전달 id(중복 방지), 설치 -> 프로젝트 연결, 실패 job 의 분류 결과와 마스킹된 로그 구간. 토큰·비공개 키는 저장하지 않는다.
"""
from __future__ import annotations


class MemoryStore:
    def __init__(self):
        self.deliveries: dict[str, tuple[str, str]] = {}
        self.installations: dict[int, dict] = {}
        self.failures: dict[tuple[int, int], dict] = {}

    def seen(self, delivery_id: str) -> bool:
        return delivery_id in self.deliveries

    def mark(self, delivery_id: str, event: str, outcome: str) -> None:
        self.deliveries[delivery_id] = (event, outcome)

    def installation(self, installation_id: int) -> dict | None:
        return self.installations.get(installation_id)

    def upsert_installation(self, installation_id: int, account_login: str, project_id=None, suspended: bool = False) -> None:
        self.installations[installation_id] = {"installation_id": installation_id, "account_login": account_login,
                                               "project_id": project_id, "suspended": suspended}

    def save_failure(self, rec: dict) -> dict:
        old = self.failures.get((rec["run_id"], rec["job_id"]))
        merged = {**(old or {}), **rec}
        self.failures[(rec["run_id"], rec["job_id"])] = merged
        return merged

    def comment_id_for(self, repo: str, pr: int) -> int | None:
        for r in self.failures.values():
            if r["repo_full_name"] == repo and r.get("pr_number") == pr and r.get("comment_id"):
                return r["comment_id"]
        return None


class SqlStore:
    """SQLAlchemy Session 하나를 받아 쓴다. 호출하는 쪽이 커밋 경계를 정한다(`commit()` 은 handler 가 요청 끝에 부른다)."""

    def __init__(self, db):
        self.db = db

    def seen(self, delivery_id: str) -> bool:
        from sqlalchemy import select
        from ..db.models import GithubDelivery
        return self.db.scalar(select(GithubDelivery.id).where(GithubDelivery.delivery_id == delivery_id)) is not None

    def mark(self, delivery_id: str, event: str, outcome: str) -> None:
        from ..db.models import GithubDelivery
        self.db.add(GithubDelivery(delivery_id=delivery_id, event=event, outcome=outcome))
        self.db.flush()

    def installation(self, installation_id: int) -> dict | None:
        from sqlalchemy import select
        from ..db.models import GithubInstallation
        r = self.db.scalar(select(GithubInstallation).where(GithubInstallation.installation_id == installation_id))
        return None if r is None else {"installation_id": r.installation_id, "account_login": r.account_login,
                                       "project_id": r.project_id, "suspended": r.suspended}

    def upsert_installation(self, installation_id: int, account_login: str, project_id=None, suspended: bool = False) -> None:
        from sqlalchemy import select
        from ..db.models import GithubInstallation
        r = self.db.scalar(select(GithubInstallation).where(GithubInstallation.installation_id == installation_id))
        if r is None:
            self.db.add(GithubInstallation(installation_id=installation_id, account_login=account_login, project_id=project_id,
                                           suspended=suspended))
        else:
            r.account_login, r.suspended = account_login, suspended
            if project_id is not None:
                r.project_id = project_id
        self.db.flush()

    def save_failure(self, rec: dict) -> dict:
        from sqlalchemy import select
        from ..db.models import GithubFailure
        r = self.db.scalar(select(GithubFailure).where(GithubFailure.run_id == rec["run_id"], GithubFailure.job_id == rec["job_id"]))
        if r is None:
            r = GithubFailure(**{k: v for k, v in rec.items() if hasattr(GithubFailure, k)})
            self.db.add(r)
        else:
            for k, v in rec.items():
                if hasattr(GithubFailure, k):
                    setattr(r, k, v)
        self.db.flush()
        return rec

    def comment_id_for(self, repo: str, pr: int) -> int | None:
        from sqlalchemy import select
        from ..db.models import GithubFailure
        return self.db.scalar(select(GithubFailure.comment_id).where(
            GithubFailure.repo_full_name == repo, GithubFailure.pr_number == pr, GithubFailure.comment_id.is_not(None)).limit(1))
