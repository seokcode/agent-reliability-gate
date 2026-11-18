"""사람 답의 DB 저장소: `arg.human_queue.HumanStore`(파일)와 같은 인터페이스(get/put)다. 커밋 경계는 호출하는 쪽이 정한다."""
from __future__ import annotations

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

    def put(self, log_digest: str, answer: str, node_digest: str = "", by: str = "", at: str = "") -> None:
        r = self._row(log_digest, node_digest)
        if r is None:
            self.db.add(HumanAnswer(project_id=self.project_id, log_digest=log_digest, node_digest=node_digest, answer=answer, answered_by=by or "unknown"))
        else:
            r.answer, r.answered_by = answer, by or r.answered_by
        self.db.flush()

    def __len__(self) -> int:
        from sqlalchemy import func
        return self.db.scalar(select(func.count()).select_from(HumanAnswer).where(HumanAnswer.project_id == self.project_id)) or 0
