"""데모용 실제 데이터 생성: 실행 중인 ARG API 에 '실제 평가 결과 fixture'를 올려
run → 비교 → release 결정 → 승인 → 사람 검토 큐까지 진짜 레코드를 남긴다(가짜 시드가 아니라 실제 API 흐름).

ARG 가 '하는 일'을 그대로 한 바퀴 돈다: 모델·프롬프트 변경 전(base)/후(head)를 같은 데이터셋으로 비교해 품질 회귀를 판정.

사용:
  python scripts/demo_seed.py --api http://127.0.0.1:8000 --email demo@arg.local --password '...'
  (세션 로그인으로 인증한다. platform_admin 계정이어야 프로젝트 생성 가능.)
비밀값은 인자로만 받고 출력하지 않는다. 같은 slug 가 있으면 멱등적으로 재사용한다.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
FX = ROOT / "tests" / "fixtures"


class Client:
    def __init__(self, api: str):
        self.api = api.rstrip("/")
        self.cookie = ""

    def _req(self, method: str, path: str, body=None, auth_path=False):
        url = f"{self.api}{path}" if auth_path else f"{self.api}/v1{path}"
        data = None if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if self.cookie:
            headers["Cookie"] = self.cookie
        req = urllib.request.Request(url, method=method, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                set_cookie = r.headers.get("Set-Cookie")
                if set_cookie:
                    self.cookie = set_cookie.split(";")[0]
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read())
            except Exception:
                return e.code, {}

    def login(self, email: str, password: str):
        st, _ = self._req("POST", "/auth/login", {"email": email, "password": password}, auth_path=True)
        return st

    def get(self, path):
        return self._req("GET", path)

    def post(self, path, body=None):
        return self._req("POST", path, body)


def with_safety(doc: dict) -> dict:
    """safety 지표가 없는 fixture 에 safety=1.0 요약을 붙인다(기본 정책이 safety 를 필수로 요구)."""
    names = {m["name"] for m in doc["summary"]["metrics"]}
    if "safety" not in names:
        doc["summary"]["metrics"].append({"name": "safety", "mean": 1.0, "stddev": 0.0, "n": 72,
                                          "unit": "ratio", "direction": "higher_is_better", "source": "rule"})
    return doc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--slug", default="demo")
    a = ap.parse_args()

    c = Client(a.api)
    if c.login(a.email, a.password) != 200:
        print("로그인 실패(이메일/비밀번호 확인)", file=sys.stderr)
        return 1
    s = a.slug
    log = lambda m: print(m, flush=True)

    # 1) 프로젝트(멱등)
    st, _ = c.post("/projects", {"slug": s, "name": "데모: 프롬프트 변경 검증"})
    log(f"프로젝트 {s}: {st}")
    me = c.get("/auth/me")[1]
    # 자기 자신을 각 역할로 둘 필요는 없다(platform_admin 은 전 권한). 데모 멤버를 하나 추가해 멤버 표시.
    c.post(f"/projects/{s}/members", {"subject": me.get("subject", a.email), "role": "admin"})

    base = with_safety(json.loads((FX / "base.json").read_text(encoding="utf-8")))
    head = with_safety(json.loads((FX / "head.json").read_text(encoding="utf-8")))
    dsm = base["run"]["dataset"]

    # 2) 데이터셋 등록 + 승인
    st, ds = c.post(f"/projects/{s}/datasets", {"name": dsm["id"], "version": dsm["version"],
                                                "digest": dsm["digest"], "n_cases": dsm["n_cases"]})
    if st == 409:
        ds = next(d for d in c.get(f"/projects/{s}/datasets")[1] if d["name"] == dsm["id"] and d["version"] == dsm["version"])
    log(f"데이터셋: {st} id={ds.get('id')}")
    c.post(f"/projects/{s}/datasets/{ds['id']}/approve", {"evidence": "데모: 데이터셋 지문 확인"})

    # 3) 정책 등록 + 기준값 승인
    import yaml
    spec = yaml.safe_load((ROOT / "policies" / "default.yaml").read_text(encoding="utf-8"))
    st, po = c.post(f"/projects/{s}/policies", {"spec": spec, "git_ref": "policies/default.yaml"})
    if st not in (201, 200):
        pols = c.get(f"/projects/{s}/policies")[1]
        po = pols[-1] if pols else po
    log(f"정책: {st} id={po.get('id')}")
    c.post(f"/projects/{s}/policies/{po['id']}/approve-thresholds", {"evidence": "데모: release 기준값 확인"})

    # 4) base/head 실행 + 실제 결과 업로드
    run_ids = {}
    for ref, doc in (("base", base), ("head", head)):
        ag = doc["run"]["agent"]
        st, r = c.post(f"/projects/{s}/runs", {"dataset_id": ds["id"], "ref": ref, "model": ag["model"],
                                               "prompt_id": ag["prompt_id"], "repeats": doc["run"]["repeats"]})
        if st == 202:
            c.post(f"/projects/{s}/runs/{r['id']}/result", {"status": "succeeded", "result": doc})
            run_ids[ref] = r["id"]
        log(f"실행 {ref}: {st} id={r.get('id')}")

    # 5) 비교 + release 결정(정직하게 — 승인됐으니 fail 이면 fail 로 남는다)
    st, cmp_ = c.post(f"/projects/{s}/comparisons", {"base_run_id": run_ids["base"], "head_run_id": run_ids["head"]})
    log(f"비교: {st} id={cmp_.get('id')}")
    st, dec = c.post(f"/projects/{s}/comparisons/{cmp_['id']}/decision", {"policy_id": po["id"]})
    log(f"release 결정: {st} decision={dec.get('decision')} (exit={dec.get('exit_code')})")

    # 6) 사람 검토 큐 생성 + head 실행의 후보 채우기(실제 우선순위 계산)
    st, q = c.post(f"/projects/{s}/queues", {"name": f"회귀 검토 {head['run']['run_id']}", "score_config_ids": []})
    if st == 409:
        q = next(x for x in c.get(f"/projects/{s}/queues")[1] if x["name"].startswith("회귀 검토"))
    st2, pop = c.post(f"/projects/{s}/queues/{q['id']}/populate", {"run_id": run_ids["head"]})
    log(f"검토 큐: {st} id={q.get('id')} / populate added={pop.get('added')}")

    log(f"\n완료. 웹에서 프로젝트 '{s}' 의 비교·결정·검토 큐를 확인하세요.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
