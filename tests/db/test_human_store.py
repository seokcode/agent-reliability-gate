"""사람 답의 DB 저장(arg/db/human_store.py, human_answers): 저장·재사용·노드 지문 무효화·프로젝트 분리·질문 선별 연동."""
import pathlib

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import StaticPool

from arg import human_queue as hq
from arg.db.human_store import SqlHumanStore
from arg.db.models import Base, HumanAnswer, Project
from arg.db.session import make_session_factory
from arg.tree import load, node_digest

TREE = load(pathlib.Path(__file__).resolve().parents[2] / "trees" / "example-ci-failure.yaml")


@pytest.fixture
def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with make_session_factory(eng)() as s:
        a, b = Project(slug="a", name="A"), Project(slug="b", name="B")
        s.add_all([a, b])
        s.commit()
        yield s, a.id, b.id


def test_put_get_update_and_len(db):
    s, a, _ = db
    st = SqlHumanStore(s, a)
    assert st.get("d1") is None and len(st) == 0
    st.put("d1", "permission_denied", by="kim")
    assert st.get("d1") == "permission_denied" and len(st) == 1
    st.put("d1", "other", by="lee")                          # 같은 키는 갱신(중복 행 없음)
    assert st.get("d1") == "other" and len(st) == 1
    assert s.query(HumanAnswer).one().answered_by == "lee"


def test_node_digest_and_project_isolation(db):
    s, a, b = db
    nd = node_digest(TREE, "q3")
    SqlHumanStore(s, a).put("d1", "x", nd, by="kim")
    assert SqlHumanStore(s, a).get("d1", nd) == "x" and SqlHumanStore(s, a).get("d1", "other-node") is None and SqlHumanStore(s, a).get("d1") is None
    assert SqlHumanStore(s, b).get("d1", nd) is None              # 다른 프로젝트의 답은 재사용되지 않는다


def test_unique_key_is_enforced_at_the_database(db):
    s, a, _ = db
    s.add(HumanAnswer(project_id=a, log_digest="d", node_digest="", answer="x", answered_by="k"))
    s.commit()
    s.add(HumanAnswer(project_id=a, log_digest="d", node_digest="", answer="y", answered_by="k"))
    with pytest.raises(IntegrityError):
        s.commit()


def test_select_questions_reuses_database_answers(db):
    s, a, _ = db
    st = SqlHumanStore(s, a)
    st.put("da", "y", by="kim")
    items = [{"case_id": "c1", "log_digest": "da", "base_label": "x", "head_label": "y", "status": "disputed", "source": "model", "label": "x"},
             {"case_id": "c2", "log_digest": "db", "base_label": "x", "head_label": "y", "status": "disputed", "source": "model", "label": "x"}]
    r = hq.select_questions(items, store=st)
    assert [q["case_id"] for q in r["ask"]] == ["c2"] and r["reused"] == [{"case_id": "c1", "answer": "y"}]
