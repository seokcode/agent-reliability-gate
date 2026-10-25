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

    st, d1 = call(api, tok["eval"], "POST", f"/projects/{s}/comparisons/{cid}/decision", {"policy_id": po["id"]})
    check("① 미승인 → not_ready, 종료 코드 1", st == 201 and d1["decision"] == "not_ready" and d1["exit_code"] == 1, f"{st} {d1.get('decision')}")
    st, _ = call(api, tok["approver"], "POST", f"/projects/{s}/decisions/{d1['id']}/override", {"reason": "승인 없이 통과시키려는 시도(거절되어야 함)"})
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
    st, log = call(api, tok["approver"], "GET", f"/projects/{s}/audit?limit=200")
    actions = {x["action"] for x in log} if isinstance(log, list) else set()
    check("감사 로그에 승인·결정·override 기록", {"dataset.approve", "decision.create", "decision.override"} <= actions, str(sorted(actions)))

    failed = [n for n, ok, _ in STEPS if not ok]
    print(f"\n{len(STEPS) - len(failed)}/{len(STEPS)} 통과" + (f", 실패: {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
