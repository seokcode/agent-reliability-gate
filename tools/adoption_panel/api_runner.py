"""OpenAI·Upstage 모델로 도입 팀을 돌리는 실행기(패널의 API 모델 팀). 이 파일만 네트워크·모델 호출을 한다.

- 파일을 읽고 쓸 수 없는 모델이므로 팀 지시문과 읽을 문서(README, policy-authoring, 예제 정책·검사, 배정된 시나리오 설명)를
  요청에 직접 넣고, 모델이 돌려준 JSON 을 팀 파일(policy.yaml, checks/, expected.json, friction.json)로 쓴다.
- 팀 파일의 `author` 는 이 실행기가 팀 id 로 넣는다(모델이 쓴 값이 아님). 대신 `api_meta.json` 에 제공자·모델·토큰 수를 남긴다.
- 키는 `--env-file` 에서 OPENAI_API_KEY, UPSTAGE_API_KEY 두 이름만 읽는다. 값은 어디에도 출력·저장하지 않는다.
- 시나리오의 `expected` 는 요청에 넣지 않는다(공개용 설명 사본만 쓴다).
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

try:
    from .translate import translate
except ImportError:          # 스크립트로 직접 실행할 때
    from translate import translate

ROOT = pathlib.Path(__file__).resolve().parents[2]
ENDPOINTS = {"openai": "https://api.openai.com/v1/chat/completions", "upstage": "https://api.upstage.ai/v1/chat/completions"}
KEY_NAMES = {"openai": "OPENAI_API_KEY", "upstage": "UPSTAGE_API_KEY"}
DECISIONS = ("pass", "warn", "fail", "not_ready")
REASON_CODES = ("doc_missing", "doc_unclear", "schema_error", "feature_missing", "data_unavailable", "other")

SYSTEM = ("너는 ARG(Agent Reliability Gate)를 처음 도입하려는 가상의 팀이다. 아래 사용자 메시지에 팀 카드와 읽을 문서가 모두 들어 있다. "
          "문서에 없는 기능을 지어내지 말고, 모르는 것은 막힌 점(friction)으로 적는다. 반드시 JSON 객체 하나만 출력한다(설명·코드펜스 없이).")
FORMAT = """
## 출력 형식(JSON 객체 하나)
{
  "policy_yaml": "팀 정책 YAML 전문(문자열)",
  "checks": {"파일이름.yaml": "평가 템플릿 YAML 전문", "...": "필요할 때만. 없으면 {}"},
  "expected": {"<시나리오 id>": {"decision": "pass|warn|fail|not_ready", "reason": "한 줄"}},
  "friction": [{"step": "...", "doc_gap": "...", "blocker": true, "reason_code": "doc_missing|doc_unclear|schema_error|feature_missing|data_unavailable|other"}]
}
expected 에는 아래 '배정된 시나리오 id' 만 키로 쓴다. 판정은 너희 팀 정책을 문서대로 적용한 값이다(승인이 끝났다고 가정해도 되며 그렇게 가정했다고 reason 에 적는다).
"""


SYSTEM_EN = """<role>
You are a hypothetical engineering team adopting **ARG (Agent Reliability Gate)** for the first time.
ARG compares an AI agent before and after a pull request and returns a release decision from rules the team sets.
</role>

<objective>
Using only the documents provided, write your team's policy, predict the decision for each assigned scenario,
and report every point where the documents blocked or confused you.
</objective>

<rules>
- **Use only documented features.** Never invent keys, metrics, commands or files.
- **Copy YAML keys and structure exactly** as the documented examples show them.
- **Paths are relative** to the file that contains them. Check every `inherit` value against the documented rule.
- **A check only runs if you enable it.** For every scenario you expect to fail, confirm your policy enables the check that detects it.
- If something is not documented, record it as friction instead of guessing.
- Write all text in **English**.
</rules>

<process>
1. Read `<team_card>` and note the constraints.
2. Read `<documents>`; find the policy format, inheritance, checks and approval rules.
3. Write the policy (and check templates only if needed).
4. For each `<scenario>`, apply your own policy exactly as documented.
5. List friction points.
</process>

<output_format>
Return **one JSON object only** (no prose, no code fences):

```json
{
  "policy_yaml": "full team policy YAML as a string",
  "checks": {"file_name.yaml": "full check template YAML"},
  "expected": {"<scenario id>": {"decision": "pass|warn|fail|not_ready", "reason": "one line"}},
  "friction": [{"step": "...", "doc_gap": "...", "blocker": true, "reason_code": "doc_missing|doc_unclear|schema_error|feature_missing|data_unavailable|other"}]
}
```

- `checks` is `{}` when no new template is needed.
- `expected` has exactly the assigned scenario ids. You may assume approval is complete; say so in `reason`.
</output_format>"""


def build_messages_en(card: dict, out_dir: pathlib.Path, root: pathlib.Path, tr) -> list[dict]:
    """영어 XML·Markdown 프롬프트. 내용은 build_messages 와 같고 언어와 구조만 다르다. tr(text) 는 영어 번역."""
    docs = [f'<document path="{rel}">\n{tr(body)}\n</document>' for rel, body in doc_files(root)]
    scn = [f'<scenario id="{s}">\n{tr(_read(out_dir / "scenarios_public" / (s + ".md")))}\n</scenario>' for s in card["scenarios"]]
    fields = (("team", card["team_id"]), ("company", card["company"]), ("agent_type", card["segment"]), ("ci_stack", card["stack"]),
              ("risk_profile", card["risk_profile"]), ("constraints", "; ".join(card["constraints"])))
    info = "\n".join(f"- **{k}**: {v if k == 'team' else tr(v).strip()}" for k, v in fields)
    user = (f"<team_card>\n{info}\n- Judge realistically for this company (regulation, size, staff).\n</team_card>\n\n"
            "<documents>\n" + "\n\n".join(docs) + "\n</documents>\n\n<scenarios>\n" + "\n\n".join(scn) + "\n</scenarios>\n\n"
            f"<task>\nFollow the process and return the JSON object. Assigned scenario ids: {', '.join(card['scenarios'])}\n</task>\n")
    return [{"role": "system", "content": SYSTEM_EN}, {"role": "user", "content": user}]


def load_keys(env_file: pathlib.Path | None) -> dict[str, str]:
    keys = {}
    wanted = set(KEY_NAMES.values())
    if env_file and env_file.exists():
        for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r"\s*([A-Z_]+)\s*=\s*(.*)\s*$", line)
            if m and m.group(1) in wanted:
                keys[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    for n in wanted:
        if n not in keys and os.environ.get(n):
            keys[n] = os.environ[n]
    return keys


def _read(p: pathlib.Path) -> str:
    return p.read_text(encoding="utf-8")


def doc_files(root: pathlib.Path) -> list[tuple[str, str]]:
    out = [(rel, _read(root / rel)) for rel in ("README.md", "docs/policy-authoring.md", "docs/adoption-burden-and-no-partner-logs.md")]
    ex = root / "examples" / "team-policies"
    for sub in ("policies", "checks"):
        out += [(f"examples/team-policies/{sub}/{f.name}", _read(f)) for f in sorted((ex / sub).glob("*")) if f.is_file()]
    return out


def docs_bundle(root: pathlib.Path) -> str:
    return "\n\n".join(f"### {rel}\n{body}" for rel, body in doc_files(root))


def build_messages(card: dict, out_dir: pathlib.Path, root: pathlib.Path, bundle: str) -> list[dict]:
    scn = []
    for s in card["scenarios"]:
        scn.append(f"### 시나리오 {s}\n{_read(out_dir / 'scenarios_public' / (s + '.md'))}")
    user = (f"## 팀 카드\n- 팀: {card['team_id']}\n- 회사: {card['company']}\n- 에이전트 종류: {card['segment']}\n- CI·스택: {card['stack']}\n"
            f"- 기준 성향: {card['risk_profile']}\n- 제약: {', '.join(card['constraints'])}\n- 회사 사정에 맞게 현실적으로 판단한다(규제·규모·인력).\n\n"
            f"## 읽을 문서(이것만 안다)\n{bundle}\n\n## 배정된 시나리오 id: {', '.join(card['scenarios'])}\n" + "\n\n".join(scn) + "\n" + FORMAT)
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def call(provider: str, model: str, key: str, messages: list[dict], timeout: int = 300, json_mode: bool = True) -> tuple[str, dict]:
    body = {"model": model, "messages": messages}
    if provider == "openai":
        body["max_completion_tokens"] = 12000
    else:
        body["max_tokens"] = 12000
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    data = json.dumps(body).encode("utf-8")
    last = None
    for attempt in range(3):
        req = urllib.request.Request(ENDPOINTS[provider], data=data, method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}", "User-Agent": "arg-adoption-panel"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                j = json.loads(r.read().decode("utf-8"))
            return j["choices"][0]["message"]["content"], j.get("usage") or {}
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:300]}"
            if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            break
        except (urllib.error.URLError, TimeoutError) as e:
            last = f"{type(e).__name__}: {e}"
            time.sleep(3)
    raise RuntimeError(last or "호출 실패")


def parse_json(text: str) -> dict:
    t = text.strip()
    m = re.search(r"\{.*\}", t, re.S)
    if m:
        t = m.group(0)
    return json.loads(t)


def write_team(out_dir: pathlib.Path, card: dict, ans: dict, meta: dict) -> list[str]:
    tid = card["team_id"]
    tdir = out_dir / "teams" / tid
    tdir.mkdir(parents=True, exist_ok=True)
    problems = []
    if not isinstance(ans.get("policy_yaml"), str) or not ans["policy_yaml"].strip():
        problems.append("policy_yaml 없음")
    else:
        (tdir / "policy.yaml").write_text(ans["policy_yaml"], encoding="utf-8")
    for name, body in (ans.get("checks") or {}).items():
        base = pathlib.Path(str(name)).name           # 경로 탈출 방지
        if re.fullmatch(r"[A-Za-z0-9_.-]+\.(ya?ml|txt)", base) and isinstance(body, str):
            (tdir / "checks").mkdir(exist_ok=True)
            (tdir / "checks" / base).write_text(body, encoding="utf-8")
    exp = ans.get("expected") or {}
    (tdir / "expected.json").write_text(json.dumps({"author": tid, "via": meta["via"], "expected": exp}, ensure_ascii=False, indent=1), encoding="utf-8")
    items = []
    for it in ans.get("friction") or []:
        if isinstance(it, dict):
            rc = it.get("reason_code") if it.get("reason_code") in REASON_CODES else "other"
            items.append({"step": str(it.get("step", ""))[:300], "doc_gap": str(it.get("doc_gap", ""))[:500], "blocker": bool(it.get("blocker")), "reason_code": rc})
    (tdir / "friction.json").write_text(json.dumps({"author": tid, "via": meta["via"], "items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
    (tdir / "api_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="panel")
    ap.add_argument("--env-file", default=None)
    ap.add_argument("--teams", default="", help="쉼표로 구분한 팀 id. 비우면 API 모델 팀 전체")
    ap.add_argument("--limit-per-provider", type=int, default=0, help="제공자마다 앞에서 N팀만(시험 호출용)")
    ap.add_argument("--dry-run", action="store_true", help="요청 크기만 출력하고 호출하지 않는다")
    ap.add_argument("--lang", choices=("en", "ko"), default="en", help="프롬프트 언어. en=영어 XML·Markdown(기본), ko=이전 형식")
    ap.add_argument("--translator", default="upstage:solar-pro4", help="--lang en 에서 문서를 옮길 모델")
    a = ap.parse_args(argv)
    out = pathlib.Path(a.out)
    st = json.loads((out / "state.json").read_text(encoding="utf-8"))
    want = {x for x in a.teams.split(",") if x}
    cards = [c for c in st["cards"] if ":" in c["model"] and (not want or c["team_id"] in want)]
    if a.limit_per_provider:
        seen, keep = {}, []
        for c in cards:
            p = c["model"].split(":")[0]
            if seen.get(p, 0) < a.limit_per_provider:
                keep.append(c)
                seen[p] = seen.get(p, 0) + 1
        cards = keep
    keys = load_keys(pathlib.Path(a.env_file) if a.env_file else None)
    bundle = docs_bundle(ROOT)
    tp, tm = a.translator.split(":", 1)

    def tr(text: str) -> str:
        def ask(system: str, user: str) -> str:
            body, _ = call(tp, tm, keys[KEY_NAMES[tp]], [{"role": "system", "content": system}, {"role": "user", "content": user}], json_mode=False)
            return body
        return translate(text, ask)
    total = {}
    rc = 0
    for c in cards:
        provider, model = c["model"].split(":", 1)
        msgs = build_messages(c, out, ROOT, bundle) if a.lang == "ko" else build_messages_en(c, out, ROOT, tr)
        chars = sum(len(m["content"]) for m in msgs)
        if a.dry_run:
            print(f"{c['team_id']} {provider}:{model} 요청 {chars:,}자 시나리오 {c['scenarios']}")
            continue
        key = keys.get(KEY_NAMES[provider])
        if not key:
            print(f"{c['team_id']}: {KEY_NAMES[provider]} 가 없다(값은 출력하지 않음)", file=sys.stderr)
            rc = 2
            continue
        t0 = time.time()
        try:
            text, usage = call(provider, model, key, msgs)
            ans = parse_json(text)
            problems = write_team(out, c, ans, {"via": f"{provider}:{model}", "usage": usage, "seconds": round(time.time() - t0, 1)})
        except Exception as e:          # 키 값은 메시지에 들어가지 않는다
            print(f"{c['team_id']} {provider}:{model} 실패: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
            rc = 1
            continue
        u = usage or {}
        t = total.setdefault(provider, [0, 0, 0])
        t[0] += 1
        t[1] += int(u.get("prompt_tokens") or 0)
        t[2] += int(u.get("completion_tokens") or 0)
        print(f"{c['team_id']} {provider}:{model} 완료 {round(time.time() - t0, 1)}초 입력 {u.get('prompt_tokens')} 출력 {u.get('completion_tokens')}" + (f" 문제 {problems}" if problems else ""))
    for p, (n, i, o) in total.items():
        print(f"합계 {p}: {n}팀, 입력 {i:,} 토큰, 출력 {o:,} 토큰")
    return rc


if __name__ == "__main__":
    sys.exit(main())
