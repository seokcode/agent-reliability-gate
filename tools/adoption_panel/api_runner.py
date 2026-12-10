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

ROOT = pathlib.Path(__file__).resolve().parents[2]
ENDPOINTS = {"openai": "https://api.openai.com/v1/chat/completions", "upstage": "https://api.upstage.ai/v1/chat/completions"}
KEY_NAMES = {"openai": "OPENAI_API_KEY", "upstage": "UPSTAGE_API_KEY"}
DECISIONS = ("pass", "warn", "fail", "not_ready")
REASON_CODES = ("doc_missing", "doc_unclear", "schema_error", "feature_missing", "data_unavailable", "other")

SYSTEM = """<goal>
**ARG(Agent Reliability Gate)** 를 처음 도입하는 팀이 문서만 보고 정책을 만들 수 있는지 확인한다.

산출물은 세 가지다.
1. 우리 팀의 정책(policy YAML)
2. 배정된 시나리오별 release 결정 예측
3. 문서에서 막히거나 헷갈린 지점(friction) 목록
</goal>

<instructions>
## Role
너는 `<situation>` 에 적힌 팀의 담당 엔지니어다. 그 회사의 규제·규모·인력에 맞게 판단한다.

## Process
1. `<team_card>` 에서 제약과 기준 성향을 확인한다.
2. `<documents>` 에서 정책 형식, 상속(`inherit`), 검사(check), 승인(approval) 규칙을 찾는다.
3. 정책을 작성한다. 평가 템플릿(check)은 기존 것으로 부족할 때만 새로 만든다.
4. 시나리오마다 작성한 정책을 문서에 적힌 대로 적용해 결정을 정한다.
5. 진행하면서 막힌 지점을 friction 으로 남긴다.

## Rules
- **문서에 있는 기능만 쓴다.** 없는 키·지표·명령·파일을 지어내면 정책이 검증에서 거부된다.
- **YAML 키와 들여쓰기 구조는 문서의 예를 따른다.** 단, 예의 경로와 값은 우리 폴더 구조와 상황에 맞게 바꾼다.
- **상대 경로는 그 값을 적은 파일이 있는 폴더 기준**이다.
- **검사는 정책에 켜야 동작한다.** `fail` 을 예상하는 시나리오마다 그것을 잡는 검사가 켜져 있는지 확인한다.
- 문서에 없으면 추측해서 채우지 말고 friction 에 적는다.

## Before you answer
- `policy_yaml` 의 모든 키를 문서에서 확인했는가
- 같은 지표(metric)를 쓰는 검사를 두 개 켜지 않았는가
- 각 `expected` 의 이유가 작성한 정책의 규칙과 맞는가
</instructions>

<output_format>
**JSON 객체 하나만** 출력한다. 설명 문장과 코드펜스를 붙이지 않는다.

{
  "policy_yaml": "팀 정책 YAML 전문(문자열)",
  "checks": {"파일이름.yaml": "평가 템플릿 YAML 전문"},
  "expected": {"<시나리오 id>": {"decision": "pass|warn|fail|not_ready", "reason": "한 줄"}},
  "friction": [{
    "step": "어느 작업에서 막혔는지",
    "doc_gap": "문서에 무엇이 없거나 불분명했는지",
    "blocker": true,
    "reason_code": "doc_missing|doc_unclear|schema_error|feature_missing|data_unavailable|other"
  }]
}

- 새 템플릿이 없으면 `checks` 는 `{}` 이다.
- `expected` 의 키는 배정된 시나리오 id 만 쓴다.
- 승인이 끝났다고 가정해도 되며, 그 경우 `reason` 에 적는다.
- `blocker` 는 그 문제 때문에 도입을 진행할 수 없을 때만 `true` 다.
</output_format>"""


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
    return "\n\n".join(f'<document path="{rel}">\n{body}\n</document>' for rel, body in doc_files(root))


def build_messages(card: dict, out_dir: pathlib.Path, root: pathlib.Path, bundle: str) -> list[dict]:
    scn = [f'<scenario id="{s}">\n{_read(out_dir / "scenarios_public" / (s + ".md"))}\n</scenario>' for s in card["scenarios"]]
    fields = (("팀", card["team_id"]), ("회사", card["company"]), ("에이전트 종류", card["segment"]), ("CI·스택", card["stack"]),
              ("기준 성향", card["risk_profile"]), ("제약", ", ".join(card["constraints"])))
    info = "\n".join(f"- **{k}**: {v}" for k, v in fields)
    user = (f"<situation>\n<team_card>\n{info}\n</team_card>\n\n<documents>\n{bundle}\n</documents>\n\n"
            "<scenarios>\n" + "\n\n".join(scn) + "\n</scenarios>\n</situation>\n\n"
            f"<task>\n`<instructions>` 의 Process 를 따라 `<goal>` 의 산출물을 JSON 객체 하나로 출력한다.\n"
            f"배정된 시나리오 id: {', '.join(card['scenarios'])}\n</task>\n")
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def call(provider: str, model: str, key: str, messages: list[dict], timeout: int = 300) -> tuple[str, dict]:
    body = {"model": model, "messages": messages}
    if provider == "openai":
        body["max_completion_tokens"] = 12000
    else:
        body["max_tokens"] = 12000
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
    total = {}
    rc = 0
    for c in cards:
        provider, model = c["model"].split(":", 1)
        msgs = build_messages(c, out, ROOT, bundle)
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
