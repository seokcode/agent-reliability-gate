"""단답/서술 구분, 기준 답, 단계 판정, 사람 질문 선별(arg/answer_type.py, refanswer.py, tiers.py, human_queue.py). 모델 호출 없음."""
import pathlib

import pytest

from arg import answer_type as at
from arg import human_queue as hq
from arg import refanswer as ra
from arg import tiers
from arg.tree import load, node_digest

TREE = load(pathlib.Path(__file__).resolve().parents[1] / "trees" / "example-ci-failure.yaml")
LABELS = ["other", "permission_denied", "missing_secret_or_config", "unspecified_failure"]


# ---------------------------------------------------------------- answer_type
def spec(**kw):
    return at.AnswerSpec(allowed=LABELS, **kw)


def test_declared_types_are_used_as_is():
    assert at.classify("긴 서술...", at.AnswerSpec(answer_type="narrative"))["basis"] == "declared"
    r = at.classify('{"label": "other"}', spec(answer_type="short"))
    assert r["type"] == "short" and r["value"] == "other" and r["basis"] == "declared"
    r = at.classify("nonsense", spec(answer_type="short"))
    assert r["value"] is None and r["problems"]


def test_inferred_short_narrative_and_mixed_with_basis():
    r = at.classify('{"label": "permission_denied", "confidence": 0.9}', spec())
    assert r["type"] == "short" and "inferred" in r["basis"]
    assert at.classify("other", spec())["type"] == "short"
    r = at.classify("권한 문제로 보이며 토큰 범위를 확인해야 한다.", spec())
    assert r["type"] == "narrative" and "inferred" in r["basis"] and r["explanation"]
    long_text = "린트 도구가 서식 위반으로 일부러 실패했다. " * 3
    r = at.classify('{"label": "other", "explanation": "' + long_text + '"}', spec())
    assert r["type"] == "mixed" and r["value"] == "other" and len(r["explanation"]) > 40
    assert at.classify('{"label": "not_in_set"}', spec())["type"] == "narrative"


def test_validate_output_and_score_short():
    assert at.validate_output('{"label": "other"}', spec()) == []
    assert at.validate_output('{"label": "zzz"}', spec()) and at.validate_output('{"x": 1}', spec())
    assert at.score_short("a", "a") == {"strict": True, "lenient": True}
    assert at.score_short("b", "a", {"b"}) == {"strict": False, "lenient": True}
    assert at.score_short(None, "a") == {"strict": None, "lenient": None}
    with pytest.raises(ValueError):
        at.AnswerSpec(answer_type="x")


# ---------------------------------------------------------------- refanswer
def test_derive_status_rules():
    assert ra.derive_status("other", rule_decided=True) == "exact"
    assert ra.derive_status("other") == "exact" and ra.derive_status(None) == "pending"
    assert ra.derive_status("other", close_flag=True) == "close"
    assert ra.derive_status("missing_secret_or_config", "missing_secret_or_config", TREE) == "exact"
    assert ra.derive_status("missing_secret_or_config", "permission_denied", TREE) == "close"      # 같은 부모 아래 형제 리프
    assert ra.derive_status("missing_secret_or_config", "other", TREE) == "disputed"
    assert ra.derive_status("a", "b") == "disputed"                                             # 트리 없으면 가까운 관계를 모른다


def test_make_validates_and_user_label_wins_with_nearest():
    r = ra.from_user_label("c1", "log text", "missing_secret_or_config", TREE, "td", "ld")
    assert r["status"] == "human" and r["source"] == "user_label" and r["nearest"] == ["permission_denied"]
    with pytest.raises(ValueError):
        ra.make("c", "l", "x", "human", "model")
    with pytest.raises(ValueError):
        ra.make("c", "l", "x", "weird")
    assert ra.make("c", "a  b\n", "x", "exact")["log_digest"] == ra.make("c", "a b", "x", "exact")["log_digest"]


def test_score_strict_lenient_and_pending_is_excluded():
    ref = ra.make("c", "l", "missing_secret_or_config", "close", nearest=["permission_denied"])
    assert ra.score(ref, "missing_secret_or_config") == {"strict": True, "lenient": True}
    assert ra.score(ref, "permission_denied") == {"strict": False, "lenient": True}
    assert ra.score(ref, "other")["lenient"] is False
    pend = ra.make("c", "l", None, "pending")
    assert ra.score(pend, "other") == {"strict": None, "lenient": None}
    refs = [ra.make("a", "1", "x", "exact"), ra.make("b", "2", "x", "exact"), pend]
    acc = ra.scored_accuracy(refs, {"a": "x", "b": "y", "c": "x"})
    assert acc == {"n": 2, "strict": 0.5, "lenient": 0.5, "excluded": 1}


def test_comparable_requires_same_cases_tree_label_set_and_labels():
    b = [ra.make("a", "1", "x", "exact", tree_digest="t", label_set_digest="l")]
    assert ra.comparable(b, list(b))["ok"]
    h = [ra.make("a", "1", "x", "exact", tree_digest="t2", label_set_digest="l")]
    assert "트리 지문" in ra.comparable(b, h)["reasons"][0]
    h = [ra.make("z", "1", "x", "exact", tree_digest="t", label_set_digest="l")]
    assert not ra.comparable(b, h)["ok"]
    h = [ra.make("a", "1", "y", "exact", tree_digest="t", label_set_digest="l")]
    assert "기준 라벨이 다르다" in ra.comparable(b, h)["reasons"][0]
    d = ra.distribution([ra.make("a", "1", "x", "exact"), ra.make("b", "2", None, "pending")])
    assert d["by_status"]["pending"] == 1 and d["pending"] == 1 and d["by_source"]["model"] == 2


# ---------------------------------------------------------------- tiers
def test_rule_decides_and_stops():
    r = tiers.decide("c", rule="other")
    assert (r.made_by, r.reached, r.status) == ("R", ["R"], "exact")


def test_main_only_when_no_condition_hits_and_cross_conditions_trigger():
    ok = tiers.decide("c", main={"label": "compile_error", "evidence_score": 0.9})
    assert ok.made_by == "M" and ok.cross_reasons == [] and ok.status == "exact"
    cases = {
        "high_risk": {"label": "permission_denied"}, "low_evidence": {"label": "x", "evidence_score": 0.1},
        "format_error": {"label": "x", "format_error": True}, "ambiguous_label": {"label": "other"},
        "close_flag": {"label": "x", "close": True},
    }
    for reason, main in cases.items():
        r = tiers.decide("c", main=main)
        assert reason in r.cross_reasons and r.status == "pending" and r.made_by == "M", reason
    jc = tiers.TierConfig(jev_min_prob=0.8)
    assert "jev_low" in tiers.decide("c", main={"label": "x", "jev_prob": 0.5}, cfg=jc).cross_reasons
    assert tiers.decide("c", main={"label": "x", "jev_prob": 0.5}).cross_reasons == []     # jev 기본 꺼짐


def test_cross_agreement_close_disputed_and_human_candidate():
    m = {"label": "missing_secret_or_config"}
    same = tiers.decide("c", main=m, cross={"label": "missing_secret_or_config"}, tree=TREE)
    assert (same.made_by, same.status, same.human_candidate, same.reached) == ("X", "exact", False, ["R", "M", "X"])
    close = tiers.decide("c", main=m, cross={"label": "permission_denied"}, tree=TREE)
    assert close.status == "close" and not close.human_candidate
    far = tiers.decide("c", main=m, cross={"label": "other"}, tree=TREE, same_provider=True)
    assert far.status == "disputed" and far.human_candidate and far.same_provider


def test_conditions_can_be_turned_off_and_unknown_rejected():
    cfg = tiers.TierConfig(conditions=("high_risk",))
    assert tiers.decide("c", main={"label": "other"}, cfg=cfg).cross_reasons == []
    with pytest.raises(ValueError):
        tiers.TierConfig(conditions=("nope",))


def test_cross_call_rate_measurement():
    rs = [tiers.decide("a", main={"label": "ok"}), tiers.decide("b", main={"label": "other"}),
          tiers.decide("c", main={"label": "other"}, cross={"label": "x"}, tree=TREE)]
    m = tiers.cross_call_rate(rs)
    assert m["units"] == 3 and m["cross_needed"] == 2 and m["cross_done"] == 1 and m["disagree"] == 1
    assert m["by_condition"] == {"ambiguous_label": 2}


# ---------------------------------------------------------------- human_queue
def it(cid, base, head, status="disputed", source="model", label="a", digest=None, **kw):
    return {"case_id": cid, "log_digest": digest or cid, "base_label": base, "head_label": head, "status": status, "source": source,
            "label": label, **kw}


def test_no_impact_is_not_asked_and_known_answers_are_not_asked():
    items = [it("a", "x", "x"), it("b", "x", "y"), it("c", "x", "y", status="exact"), it("d", "x", "y", source="user_label", status="human")]
    r = hq.select_questions(items)
    assert [q["case_id"] for q in r["ask"]] == ["b"] and r["skipped_no_impact"] == ["a"]


def test_grouping_by_log_digest_cap_and_priority_order():
    items = [it("a", "x", "y", status="pending", digest="d1"), it("b", "x", "y", status="close", digest="d2"),
             it("c", "x", "y", status="disputed", digest="d3"), it("d", "x", "y", status="disputed", digest="d3")]
    r = hq.select_questions(items, cap=2)
    assert [q["case_id"] for q in r["ask"]] == ["c", "b"] and r["ask"][0]["also_cases"] == ["d"]       # disputed -> close -> pending
    assert [q["case_id"] for q in r["deferred"]] == ["a"] and r["groups"] == 3


def test_store_reuse_and_node_digest_invalidates_only_changed_subtree(tmp_path):
    store = hq.HumanStore(tmp_path / "h.json")
    nd = node_digest(TREE, "q3")
    store.put("d1", "permission_denied", nd, by="kim")
    again = hq.HumanStore(tmp_path / "h.json")
    assert again.get("d1", nd) == "permission_denied" and len(again) == 1
    r = hq.select_questions([it("a", "x", "y", digest="d1")], store=again, node=nd)
    assert r["ask"] == [] and r["reused"] == [{"case_id": "a", "answer": "permission_denied"}]
    d = TREE.to_dict()
    d["nodes"]["q3"]["question"] = "바뀐 질문"
    from arg.tree.schema import parse
    t2 = parse(d)
    assert node_digest(t2, "q3") != nd and node_digest(t2, "q2") != node_digest(TREE, "q2")     # q2 는 q3 를 지나므로 같이 바뀐다
    assert node_digest(t2, "leaf_other") == node_digest(TREE, "leaf_other")                       # 안 바뀐 가지는 그대로
    assert hq.select_questions([it("a", "x", "y", digest="d1")], store=again, node=node_digest(t2, "q3"))["ask"]


def test_delta_range_and_range_decides_whether_to_ask():
    known = [it(f"k{i}", "x", "x", status="exact", label="x") for i in range(8)]          # 확정 8건: base·head 모두 맞음
    pend = [it("p1", "x", "y", status="disputed", label=None), it("p2", "x", "y", status="disputed", label=None)]
    r = hq.delta_range(known + pend)
    assert r["n"] == 10 and r["worst_pp"] == pytest.approx(-20.0) and r["best_pp"] == pytest.approx(20.0)
    assert hq.range_needs_human(known + pend, max_drop_pp=3.0)          # 범위가 임계값 -3 에 걸친다 -> 묻는다
    big = [it(f"k{i}", "x", "x", status="exact", label="x") for i in range(98)] + pend[:1]
    assert not hq.range_needs_human(big, max_drop_pp=3.0)               # 최악도 -1%p 라 임계값 안 -> 묻지 않는다
    assert hq.delta_range([])["n"] == 0


def test_review_sample_priority_then_random_and_apply_answers():
    items = [it("a", "x", "y", status="close"), it("b", "x", "x", status="exact", high_risk=True), it("c", "x", "x", status="exact"),
             it("d", "x", "x", status="exact"), it("e", "x", "y", source="user_label", status="human")]
    s = hq.review_sample(items, n=2, seed=1)
    assert [p["case_id"] for p in s["priority"]] == ["a", "b"] and all(r["case_id"] in ("c", "d") for r in s["random"])
    assert "추정" in s["note"]
    out = hq.apply_answers(items, {"a": "y"})
    assert out[0]["status"] == "human" and out[0]["source"] == "human_review" and out[0]["label"] == "y" and out[1] is items[1]
