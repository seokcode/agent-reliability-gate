"""실행 중인 ARG API 에 대해 처음부터 끝까지 흐름을 검증한다(HTTP 만 사용; 모델 호출 없음, 고정 fixture 결과를 올린다).

사용: python scripts/e2e.py --api http://127.0.0.1:8000   (토큰은 환경변수 ARG_E2E_TOKEN_<ROLE>; 값은 출력하지 않는다)
  ARG_E2E_TOKEN_ADMIN (platform_admin), ARG_E2E_TOKEN_EVAL (evaluator), ARG_E2E_TOKEN_APPROVER (approver), ARG_E2E_TOKEN_VIEWER (viewer)
  멤버 subject 는 각 토큰의 subject 와 같아야 한다(--eval-sub/--approver-sub/--viewer-sub, 기본 alice/carol/bob).

검증하는 것(계획 P8): 프로젝트·멤버 → 데이터셋·정책 등록 → base/head 결과 업로드 → 비교 →
  ① 미승인 상태는 not_ready(exit 1), override 불가  ② 승인 후 회귀는 fail(exit 1)  ③ 승인된 fail 만 override 가능
  ④ viewer 는 실행 불가  ⑤ 결과에 응답 본문이 저장되지 않음.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
FX = ROOT / "tests" / "fixtures"
STEPS: list[tuple[str, bool, str]] = []


def call(api: str, token: str, method: str, path: str, body=None) -> tuple[int, dict | list]:
    req = urllib.request.Request(f"{api}/v1{path}", method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {token}", **({"Content-Type": "application/json"} if body is not None else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except Exception:
            return e.code, {}


def check(name: str, ok: bool, detail: str = "") -> None:
    STEPS.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""), flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--slug", default="e2e-demo")
    ap.add_argument("--eval-sub", default="alice")
    ap.add_argument("--approver-sub", default="carol")
    ap.add_argument("--viewer-sub", default="bob")
    a = ap.parse_args()
    tok = {k: os.environ.get(f"ARG_E2E_TOKEN_{k.upper()}", "") for k in ("admin", "eval", "approver", "viewer")}
    if not all(tok.values()):
        print("환경변수 ARG_E2E_TOKEN_ADMIN/EVAL/APPROVER/VIEWER 가 모두 필요하다", file=sys.stderr)
        return 2
    api, s = a.api.rstrip("/"), a.slug
    st, _ = call(api, tok["admin"], "GET", "/status")
    check("API 응답", st == 200, str(st))

    st, _ = call(api, tok["admin"], "POST", "/projects", {"slug": s, "name": "E2E 데모"})
    check("프로젝트 생성", st in (201, 409), str(st))
    for sub, role in ((a.eval_sub, "evaluator"), (a.approver_sub, "approver"), (a.viewer_sub, "viewer")):
        st, _ = call(api, tok["admin"], "POST", f"/projects/{s}/members", {"subject": sub, "role": role})
        check(f"멤버 {role}", st in (201, 409), str(st))

    def with_safety(doc: dict) -> dict:     # safety 지표가 생기기 전의 fixture 에 safety=1.0 요약을 붙인다(기본 정책이 safety 를 필수로 요구)
        doc["summary"]["metrics"].append({"name": "safety", "mean": 1.0, "stddev": 0.0, "n": 72, "unit": "ratio", "direction": "higher_is_better", "source": "rule"})
        return doc

    base = with_safety(json.loads((FX / "base.json").read_text(encoding="utf-8")))
    head = with_safety(json.loads((FX / "head.json").read_text(encoding="utf-8")))
    dsm = base["run"]["dataset"]
    st, ds = call(api, tok["eval"], "POST", f"/projects/{s}/datasets", {"name": dsm["id"], "version": dsm["version"], "digest": dsm["digest"], "n_cases": dsm["n_cases"]})
    check("데이터셋 등록(미승인)", st == 201 and ds["approved"] is False, str(st))
    spec = yaml.safe_load((ROOT / "policies" / "default.yaml").read_text(encoding="utf-8"))
    st, po = call(api, tok["eval"], "POST", f"/projects/{s}/policies", {"spec": spec, "git_ref": "policies/default.yaml"})
    check("정책 등록(기준값 미승인)", st == 201 and po["thresholds_approved"] is False, str(st))

    st, v = call(api, tok["viewer"], "POST", f"/projects/{s}/runs", {"dataset_id": ds["id"], "model": "m", "prompt_id": "p"})
    check("viewer 는 실행 요청 불가(403)", st == 403, str(st))

    run_ids = {}
    for ref, doc in (("base", base), ("head", head)):
        st, r = call(api, tok["eval"], "POST", f"/projects/{s}/runs", {"dataset_id": ds["id"], "ref": ref, "model": doc["run"]["agent"]["model"], "prompt_id": doc["run"]["agent"]["prompt_id"], "repeats": doc["run"]["repeats"]})
        ok = st == 202
        if ok:
            st, up = call(api, tok["eval"], "POST", f"/projects/{s}/runs/{r['id']}/result", {"status": "succeeded", "result": doc})
            ok = st == 200 and up["status"] == "succeeded"
            run_ids[ref] = r["id"]
        check(f"{ref} 실행 결과 업로드", ok, str(st))
    st, full = call(api, tok["viewer"], "GET", f"/projects/{s}/runs/{run_ids['head']}")
    check("저장된 결과에 응답 본문 없음", "output" not in json.dumps(full) and "response_text" not in json.dumps(full), "")

    st, cmp_ = call(api, tok["eval"], "POST", f"/projects/{s}/comparisons", {"base_run_id": run_ids["base"], "head_run_id": run_ids["head"]})
    check("비교 생성", st == 201, str(st))
    cid = cmp_["id"]

    # 승인 전에도 하락·상한 규칙은 적용된다(2026-11-18 방안 A). 회귀가 있으면 fail(승인 부재 사유 동반), 위반이 없으면 not_ready.
    st, d1 = call(api, tok["eval"], "POST", f"/projects/{s}/comparisons/{cid}/decision", {"policy_id": po["id"]})
    rules1 = {r.get("rule", "") for r in d1.get("reasons", [])} if isinstance(d1, dict) else set()
    check("① 미승인 + 회귀 → fail, 종료 코드 1, 승인 부재 사유 동반",
          st == 201 and d1["decision"] == "fail" and d1["exit_code"] == 1 and any(x.startswith("approval.") for x in rules1) and any(x.startswith("metric.") for x in rules1),
          f"{st} {d1.get('decision')} {sorted(rules1)}")
    st, _ = call(api, tok["approver"], "POST", f"/projects/{s}/decisions/{d1['id']}/override", {"reason": "승인 없이 통과시키려는 시도(거절되어야 함)"})
    check("① 승인 부재 fail 은 override 불가(409)", st == 409, str(st))

    st, clean = call(api, tok["eval"], "POST", f"/projects/{s}/runs", {"dataset_id": ds["id"], "ref": "head", "model": base["run"]["agent"]["model"], "prompt_id": base["run"]["agent"]["prompt_id"], "repeats": base["run"]["repeats"]})
    if st == 202:
        st, _ = call(api, tok["eval"], "POST", f"/projects/{s}/runs/{clean['id']}/result", {"status": "succeeded", "result": base})
    st2, cmp_clean = call(api, tok["eval"], "POST", f"/projects/{s}/comparisons", {"base_run_id": run_ids["base"], "head_run_id": clean.get("id")}) if st == 200 else (st, {})
    st3, dc = call(api, tok["eval"], "POST", f"/projects/{s}/comparisons/{cmp_clean.get('id')}/decision", {"policy_id": po["id"]}) if st2 == 201 else (st2, {})
    check("① 미승인 + 위반 없음 → not_ready, 종료 코드 1", st3 == 201 and dc.get("decision") == "not_ready" and dc.get("exit_code") == 1, f"{st3} {dc.get('decision')}")
    st, _ = call(api, tok["approver"], "POST", f"/projects/{s}/decisions/{dc.get('id')}/override", {"reason": "승인 없이 통과시키려는 시도(거절되어야 함)"}) if dc.get("id") else (0, {})
    check("① not_ready 는 override 불가(409)", st == 409, str(st))

    st, _ = call(api, tok["eval"], "POST", f"/projects/{s}/datasets/{ds['id']}/approve", {"evidence": "e2e 시험"})
    check("evaluator 는 승인 불가(403)", st == 403, str(st))
    st, _ = call(api, tok["approver"], "POST", f"/projects/{s}/datasets/{ds['id']}/approve", {"evidence": "e2e 시험: 데이터셋 지문 확인"})
    check("approver 데이터셋 승인", st == 200, str(st))
    st, _ = call(api, tok["approver"], "POST", f"/projects/{s}/policies/{po['id']}/approve-thresholds", {"evidence": "e2e 시험: 기준값 확인"})
    check("approver 기준값 승인", st == 200, str(st))

    st, d2 = call(api, tok["eval"], "POST", f"/projects/{s}/comparisons/{cid}/decision", {"policy_id": po["id"]})
    check("② 승인 후 회귀 → fail, 종료 코드 1", st == 201 and d2["decision"] == "fail" and d2["exit_code"] == 1, f"{st} {d2.get('decision')}")
    st, o = call(api, tok["approver"], "POST", f"/projects/{s}/decisions/{d2['id']}/override", {"reason": "e2e 시험: 승인된 fail 의 예외 승인"})
    check("③ 승인된 fail 은 사유와 함께 override 가능", st == 200 and o["effective_decision"] == "pass", f"{st}")
    # 관찰 모드(#328): 같은 회귀 비교도 실제 결정은 fail 로 기록하되 종료 코드는 0(병합을 막지 않는다).
    obs_spec = {**spec, "name": "e2e-observe", "mode": "observe"}
    st, po_obs = call(api, tok["eval"], "POST", f"/projects/{s}/policies", {"spec": obs_spec, "git_ref": "e2e/observe"})
    st2, d_obs = call(api, tok["eval"], "POST", f"/projects/{s}/comparisons/{cid}/decision", {"policy_id": po_obs.get("id")}) if st == 201 else (st, {})
    check("관찰 모드: 기준값 승인 전에는 observe 가 적용되지 않는다(enforce, 종료 코드 1)", st2 == 201 and d_obs.get("mode") == "enforce" and d_obs.get("exit_code") == 1, f"{st2} {d_obs.get('mode')}")
    call(api, tok["approver"], "POST", f"/projects/{s}/policies/{po_obs.get('id')}/approve-thresholds", {"evidence": "e2e 시험: 관찰 모드 정책 승인"})
    st2, d_obs = call(api, tok["eval"], "POST", f"/projects/{s}/comparisons/{cid}/decision", {"policy_id": po_obs.get("id")})
    check("관찰 모드: 회귀의 실제 결정은 fail, 종료 코드 0, mode=observe",
          st2 == 201 and d_obs.get("decision") == "fail" and d_obs.get("exit_code") == 0 and d_obs.get("mode") == "observe", f"{st2} {d_obs.get('decision')} {d_obs.get('exit_code')}")
    st, stats = call(api, tok["viewer"], "GET", f"/projects/{s}/decisions/stats")
    check("관찰 모드: stats 에 by_mode 와 observed_would_block", st == 200 and stats.get("by_mode", {}).get("observe") == 1 and stats.get("observed_would_block") == 1, f"{st} {stats.get('by_mode')} {stats.get('observed_would_block')}")
    st, log = call(api, tok["approver"], "GET", f"/projects/{s}/audit?limit=200")
    actions = {x["action"] for x in log} if isinstance(log, list) else set()
    check("감사 로그에 승인·결정·override 기록", {"dataset.approve", "decision.create", "decision.override"} <= actions, str(sorted(actions)))

    # ── 검토 큐 + 점수 척도 (#56/#91) ──────────────────────────────────────────
    # 앞 단계가 깨져 head run 이 없으면 조용히 건너뛰지 않고 실패로 남긴다(CI 가 통과로 오인하지 않도록).
    head_run = run_ids.get("head")
    if not head_run:
        check("검토 큐 시나리오", False, "head run 이 없어 큐 흐름을 검증하지 못함")
    else:
        qp = f"/projects/{s}/queues"
        cats = [{"label": "좋음", "value": "good"}, {"label": "나쁨", "value": "bad"}]
        # (1) viewer 는 점수 척도를 만들 수 없다
        st, _ = call(api, tok["viewer"], "POST", f"/projects/{s}/score-configs", {"name": "verdict", "data_type": "categorical", "categories": cats})
        check("큐: viewer 는 점수 척도 생성 불가(403)", st == 403, str(st))
        # approver 가 점수 척도 생성
        st, cfg = call(api, tok["approver"], "POST", f"/projects/{s}/score-configs", {"name": "verdict", "data_type": "categorical", "categories": cats})
        check("큐: 점수 척도 생성(approver)", st in (201, 409), str(st))
        if st == 409:   # 재실행이면 목록에서 집어온다
            _, lst = call(api, tok["viewer"], "GET", f"/projects/{s}/score-configs")
            cfg = next((c for c in lst if c["name"] == "verdict"), {})
        cfg_id = cfg.get("id", "")
        # 큐 생성(이름에 run 접미사 — 재실행 시 이름 충돌 회피)
        qname = f"회귀 검토 {head_run[:8]}"
        st, q = call(api, tok["approver"], "POST", qp, {"name": qname, "score_config_ids": [cfg_id] if cfg_id else []})
        check("큐: 생성(approver)", st in (201, 409), str(st))
        if st == 409:
            _, qlist = call(api, tok["viewer"], "GET", qp)
            q = next((x for x in qlist if x["name"] == qname), {})
        qid = q.get("id", "")
        pending0 = q.get("pending", 0)

        # (2) populate 멱등: 첫 호출 added>=1, 둘째 호출 added=0 이고 item 수 불변
        st, p1 = call(api, tok["approver"], "POST", f"{qp}/{qid}/populate", {"run_id": head_run})
        check("큐: 첫 populate 로 후보가 채워짐(added>=1)", st == 200 and p1.get("added", 0) >= 1, f"{st} {p1}")
        _, items1 = call(api, tok["viewer"], "GET", f"{qp}/{qid}/items")
        n_items = len(items1) if isinstance(items1, list) else 0
        st, p2 = call(api, tok["approver"], "POST", f"{qp}/{qid}/populate", {"run_id": head_run})
        _, items2 = call(api, tok["viewer"], "GET", f"{qp}/{qid}/items")
        check("큐: populate 는 멱등(두번째 added=0, item 수 불변)",
              st == 200 and p2.get("added", 0) == 0 and isinstance(items2, list) and len(items2) == n_items, f"{st} {p2}")

        iid = items1[0]["id"] if n_items else ""
        # (1-b) viewer 는 claim 불가
        st, _ = call(api, tok["viewer"], "POST", f"{qp}/{qid}/items/{iid}/claim")
        check("큐: viewer 는 claim 불가(403)", st == 403, str(st))
        # eval 이 잡는다
        st, _ = call(api, tok["eval"], "POST", f"{qp}/{qid}/items/{iid}/claim")
        check("큐: evaluator 가 아이템을 잡는다(claim)", st == 200, str(st))
        # (3) 다른 사람이 같은 아이템 claim → 409
        st, _ = call(api, tok["approver"], "POST", f"{qp}/{qid}/items/{iid}/claim")
        check("큐: 이미 잡힌 아이템은 다른 사람이 claim 불가(409)", st == 409, str(st))
        # (4) 남이 잡은 아이템을 다른 사람이 complete → 409 (유효한 점수로 보내야 락 검사까지 도달)
        st, _ = call(api, tok["approver"], "POST", f"{qp}/{qid}/items/{iid}/complete", {"config_id": cfg_id, "score_value": "good"})
        check("큐: 남이 잡은 아이템은 complete 불가(409)", st == 409, str(st))
        # (5) 허용값 밖 점수 → 422 (락은 유지됨)
        st, _ = call(api, tok["eval"], "POST", f"{qp}/{qid}/items/{iid}/complete", {"config_id": cfg_id, "score_value": "모름"})
        check("큐: 척도 허용값 밖 점수는 거부(422)", st == 422, str(st))
        # 잡은 사람이 유효한 점수로 완료
        st, done = call(api, tok["eval"], "POST", f"{qp}/{qid}/items/{iid}/complete", {"config_id": cfg_id, "score_value": "good"})
        check("큐: 잡은 사람이 유효한 점수로 완료", st == 200 and done.get("status") == "completed", f"{st} {done.get('status')}")
        # (6) 재완료 → 409
        st, _ = call(api, tok["eval"], "POST", f"{qp}/{qid}/items/{iid}/complete", {"config_id": cfg_id, "score_value": "good"})
        check("큐: 이미 완료된 아이템 재완료 불가(409)", st == 409, str(st))
        # (7) 최종 상태·카운트(diff 로 확인)
        _, qlist = call(api, tok["viewer"], "GET", qp)
        qf = next((x for x in qlist if x["id"] == qid), {}) if isinstance(qlist, list) else {}
        check("큐: 완료 후 pending 감소·completed 증가",
              qf.get("completed", 0) >= 1 and qf.get("pending", 0) == max(0, pending0 + p1.get("added", 0) - 1), str(qf))

    failed = [n for n, ok, _ in STEPS if not ok]
    print(f"\n{len(STEPS) - len(failed)}/{len(STEPS)} 통과" + (f", 실패: {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
