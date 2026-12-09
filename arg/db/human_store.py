"""사람 답의 DB 저장소: `arg.human_queue.HumanStore`(파일)와 같은 인터페이스(get/put)다. 커밋 경계는 호출하는 쪽이 정한다."""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select

from .models import HumanAnswer


class SqlHumanStore:
    def __init__(self, db, project_id: uuid.UUID):
        self.db, self.project_id = db, project_id

    def _row(self, log_digest: str, node_digest: str):
        return self.db.scalar(select(HumanAnswer).where(HumanAnswer.project_id == self.project_id, HumanAnswer.log_digest == log_digest,
                                                         HumanAnswer.node_digest == node_digest))

    def get(self, log_digest: str, node_digest: str = ""):
        r = self._row(log_digest, node_digest)
        return r.answer if r is not None else None

    # 검토 기록(#336). 넘기지 않은 값은 그대로 둔다(예전 호출과 호환)
    RECORD = ("route_reason", "cause", "reason", "model_answer", "queued_at", "answered_at")

    def put(self, log_digest: str, answer: str, node_digest: str = "", by: str = "", at: str = "", **record) -> None:
        unknown = set(record) - set(self.RECORD)
        if unknown:
            raise ValueError(f"알 수 없는 검토 기록 필드: {sorted(unknown)}")
        r = self._row(log_digest, node_digest)
        if r is None:
            r = HumanAnswer(project_id=self.project_id, log_digest=log_digest, node_digest=node_digest, answer=answer, answered_by=by or "unknown")
            self.db.add(r)
        else:
            r.answer, r.answered_by = answer, by or r.answered_by
        for k, v in record.items():
            if v is not None:
                setattr(r, k, _ts(v) if k.endswith("_at") else v)
        self.db.flush()

    def record(self, log_digest: str, node_digest: str = "") -> dict | None:
        r = self._row(log_digest, node_digest)
        if r is None:
            return None
        return {"answer": r.answer, "answered_by": r.answered_by, **{k: (getattr(r, k).isoformat() if k.endswith("_at") and getattr(r, k) else getattr(r, k))
                                                                     for k in self.RECORD}}

    def __len__(self) -> int:
        from sqlalchemy import func
        return self.db.scalar(select(func.count()).select_from(HumanAnswer).where(HumanAnswer.project_id == self.project_id)) or 0


def _ts(v):
    if isinstance(v, dt.datetime):
        return v if v.tzinfo else v.replace(tzinfo=dt.timezone.utc)
    x = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return x if x.tzinfo else x.replace(tzinfo=dt.timezone.utc)
