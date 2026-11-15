"""`arg setup` — 사용할 제공사·판정 모델을 고르고 키 설정을 안내·기록한다.

원칙(docs/setup.md):
- 기본은 **아무 파일도 쓰지 않고 계획만 출력**한다. `--write` 를 줘야 ARG `.env` 에 쓴다(기존 파일은 `.env.bak` 로 백업, 다른 줄은 보존).
- ARG 는 제공사 키(UPSTAGE/OPENAI/ANTHROPIC ...)를 직접 읽지 않는다. 키는 **게이트웨이(LiteLLM)** 설정에 들어간다. ARG `.env` 에는
  게이트웨이 접속(`ARG_GATEWAY_URL`, `ARG_GATEWAY_KEY`)과 판정 모델 선택(`ARG_JUDGE`, `ARG_CROSS_JUDGE`)만 쓴다(ARG_ 로 시작하는 이름만).
- 키 값은 화면·로그에 출력하지 않는다. **키를 인자로 받는 옵션은 없다**(셸 기록에 남는다). 대화형에서는 getpass, 비대화형에서는 이미 설정된 환경변수만 쓴다.
- 모델 호출·토큰 소비 없음(`--check` 는 게이트웨이의 health·모델 목록 조회만 한다).
"""
from __future__ import annotations

import getpass as _getpass
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

from . import common as ac
from . import judges

# 우리가 측정한 값(arg/judges.py VALIDATION_NOTES 와 같은 값; 테스트가 일치를 확인한다). 단가는 100만 토큰당 USD(가격표 값, 확인 필요).
METRICS = {
    "solar-pro4":       dict(acc=78.8, fmt=100.0, cons=97, cost_1k=0.51, in_m=0.15, out_m=0.68),
    "gpt-6-luna":       dict(acc=75.8, fmt=100.0, cons=94, cost_1k=0.60, in_m=0.10, out_m=0.50),
    "claude-haiku-5-5": dict(acc=78.8, fmt=87.0,  cons=95, cost_1k=0.46, in_m=0.10, out_m=0.50),
    "solar-mini4":      dict(acc=66.7, fmt=100.0, cons=96, cost_1k=0.15, in_m=0.05, out_m=0.20),
    "gpt-5.4-nano":     dict(acc=63.6, fmt=99.9,  cons=91, cost_1k=0.69, in_m=0.14, out_m=1.25),
    "gpt-5-nano":       dict(acc=21.2, fmt=98.8,  cons=84, cost_1k=0.18, in_m=0.04, out_m=0.40),
}
# '교차 판정 역할' 측정(reports/20_gpt-6-luna_교차판정_검증.md; arg/judges.py CROSS_ROLE_NOTES 와 같은 값). 고위험 615쌍, 정답 final2.
CROSS_ROLE = {
    "gpt-6-luna":       dict(catch=49.3, prec=44.2, dis=26.8, common=38.2),
    "claude-haiku-5-5": dict(catch=36.5, prec=18.1, dis=48.6, common=64.0),
    "solar-mini4":      dict(catch=33.8, prec=19.7, dis=41.3, common=69.4),
}
MIN_RECOMMEND_ACC = 50.0     # 이보다 낮은 모델은 추천하지 않는다(gpt-5-nano)

# 제공사별 게이트웨이(LiteLLM) 설정 정보. 키 환경변수 이름은 제공사 표준 이름이다.
PROVIDERS = {
    "upstage":   dict(key_env="UPSTAGE_API_KEY", prefix="openai/", api_base="https://api.upstage.ai/v1"),
    "openai":    dict(key_env="OPENAI_API_KEY", prefix="openai/", api_base=None),
    "anthropic": dict(key_env="ANTHROPIC_API_KEY", prefix="anthropic/", api_base=None),
    "google":    dict(key_env="GEMINI_API_KEY", prefix="gemini/", api_base=None),
}
MODEL_NOTES = {
    "claude-haiku-5-5": "출력 상한(max_tokens)이 작으면(예: 500) 사고 토큰이 상한을 먹어 응답이 잘린다(형식 오류 약 13%). 상한을 넉넉히(예: 16000) 주면 형식 성공 100%였다(보고서 16).",
}
ARG_ENV_PREFIX = "ARG_"
DEFAULT_GATEWAY_URL = "http://127.0.0.1:4000"


# ------------------------------------------------------------------ 추천
def _rank_key(m):
    d = METRICS[m]
    return (d["acc"], d["fmt"], d["cons"], -d["cost_1k"])


def recommend(providers, main=None, cross=None) -> dict:
    """선택한 제공사에서 메인·교차를 추천한다. 사용자가 main/cross 를 주면 그대로 존중하고 경고만 붙인다(막지 않음).
    반환: {main, cross, providers, reasons[], warnings[], notes[]}"""
    provs = [p.strip().lower() for p in providers if p and p.strip()]
    reasons, warns = [], []
    cands = [m for m in METRICS if judges.provider_of(m) in provs and METRICS[m]["acc"] >= MIN_RECOMMEND_ACC]
    skipped = [m for m in METRICS if judges.provider_of(m) in provs and METRICS[m]["acc"] < MIN_RECOMMEND_ACC]
    for m in skipped:
        reasons.append(f"{m}: 정확도 {METRICS[m]['acc']}%·반복 일치 {METRICS[m]['cons']}%로 최하라 추천하지 않는다.")

    # 메인: 정확도 → 형식 성공 → 반복 일치 → 비용 순
    if main is None:
        if cands:
            main = sorted(cands, key=_rank_key, reverse=True)[0]
            reasons.append(f"메인 {main}: 선택한 제공사 중 검증된 모델에서 정확도 {METRICS[main]['acc']}%, 형식 성공 {METRICS[main]['fmt']}%, 호출 1,000회당 약 ${METRICS[main]['cost_1k']}로 가장 낫다.")
        else:
            main = judges.DEFAULT_MAIN
            warns.append(f"선택한 제공사({', '.join(provs) or '없음'})에 우리가 검증한 모델이 없어 기본 메인({main})을 제안한다. 다른 모델을 쓰려면 --main 으로 지정하고 작은 정답 세트로 먼저 확인하라.")
    else:
        reasons.append(f"메인 {main}: 사용자 지정.")

    # 교차: 교차 판정 '역할'을 측정한 모델 우선(보고서 20: 지금은 gpt-6-luna 가 가장 낫다) → 그 밖에는 다른 제공사 → 같은 제공사 저렴한 모델
    if cross is None:
        others = [m for m in cands if m != main]
        measured = [m for m in others if m in CROSS_ROLE]
        if measured:
            cross = sorted(measured, key=lambda m: CROSS_ROLE[m]["catch"], reverse=True)[0]
            cm = CROSS_ROLE[cross]
            reasons.append(f"교차 {cross}: 검증된 모델 우선 — 교차 판정 역할 측정(고위험 615쌍, 최종 정답 기준)에서 오판 포착률 {cm['catch']}%, "
                           f"갈림 정밀도 {cm['prec']}%, 메인과 함께 틀리는 비율 {cm['common']}%. 현재 기본 교차 판정은 {judges.DEFAULT_CROSS}다.")
            if cross != judges.DEFAULT_CROSS:
                best = CROSS_ROLE[judges.DEFAULT_CROSS]
                warns.append(f"{judges.DEFAULT_CROSS}(OpenAI)를 쓰지 않는 구성이라 교차 판정 성능이 낮다({cross}: 오판 포착률 {cm['catch']}% vs {best['catch']}%, "
                             f"갈림 정밀도 {cm['prec']}% vs {best['prec']}%). OpenAI 를 추가하면 {judges.DEFAULT_CROSS} 를 추천한다.")
            if judges.provider_of(cross) == judges.provider_of(main):
                warns.append(f"교차({cross})가 메인({main})과 같은 제공사라 독립성이 약하다(메인과 함께 틀리는 비율 {cm['common']}%).")
        else:
            diff = [m for m in others if judges.provider_of(m) != judges.provider_of(main)]
            if diff:
                cross = sorted(diff, key=_rank_key, reverse=True)[0]
                reasons.append(f"교차 {cross}: 메인({main})과 다른 제공사({judges.provider_of(cross)})지만 교차 판정 역할은 측정하지 않았다(분류 정확도만 측정).")
            elif others:
                cross = sorted(others, key=lambda m: METRICS[m]["cost_1k"])[0]
                reasons.append(f"교차 {cross}: 선택한 제공사가 하나뿐이라 같은 제공사의 저렴한 모델을 제안한다(호출 1,000회당 약 ${METRICS[cross]['cost_1k']}).")
            elif main != judges.DEFAULT_MAIN or judges.DEFAULT_CROSS == main:
                cross = "none"
                warns.append("교차 판정에 쓸 다른 검증 모델이 선택한 제공사에 없어 교차 판정을 끄는 구성을 제안한다(--cross 로 지정 가능). 제공사를 하나 더 추가하면 독립 교차 판정이 가능하다.")
            else:
                cross = judges.DEFAULT_CROSS
    else:
        reasons.append(f"교차 {cross}: 사용자 지정.")

    res = judges.resolve(main, cross)
    warns += res["warnings"]
    for m in (main, cross):
        if m in MODEL_NOTES and not judges.is_off(m):
            warns.append(f"{m}: {MODEL_NOTES[m]}")
    return {"main": main, "cross": cross, "providers": provs, "reasons": reasons,
            "warnings": warns, "notes": res["notes"], "same_provider": res["same_provider"]}


# ------------------------------------------------------------------ 게이트웨이(LiteLLM) 설정 조각
def gateway_config(models) -> str:
    """선택한 모델의 LiteLLM model_list 조각. 키는 `os.environ/<표준 이름>` 으로만 가리킨다(값이 없다). 단가는 확인 필요."""
    lines = ["# LiteLLM 게이트웨이 model_list 조각 (키 값은 없다: 게이트웨이 환경변수에서 읽는다).",
             "# 모델 ID·단가는 제공사 문서로 확인한 뒤 쓰라(단가는 우리 가격표 값이라 '확인 필요').", "model_list:"]
    seen = set()
    for m in models:
        if judges.is_off(m) or m in seen:
            continue
        seen.add(m)
        prov = judges.provider_of(m)
        info = PROVIDERS.get(prov)
        lines.append(f"  - model_name: {m}")
        lines.append("    litellm_params:")
        if info:
            lines.append(f"      model: {info['prefix']}{m}            # 제공사 모델 ID 확인 필요")
            if info["api_base"]:
                lines.append(f"      api_base: {info['api_base']}")
            lines.append(f"      api_key: os.environ/{info['key_env']}")
        else:
            lines.append(f"      model: <provider>/{m}              # 제공사를 알 수 없다: 직접 채우라")
            lines.append("      api_key: os.environ/<PROVIDER_KEY_ENV>")
        if m in METRICS:
            lines.append("    model_info:                              # 단가(USD/토큰), 확인 필요")
            lines.append(f"      input_cost_per_token: {METRICS[m]['in_m'] / 1e6:.10f}".rstrip("0"))
            lines.append(f"      output_cost_per_token: {METRICS[m]['out_m'] / 1e6:.10f}".rstrip("0"))
        else:
            lines.append("    # model_info: 단가를 등록하지 않으면 비용은 0 이 아니라 '모름'(null)으로 표시된다")
    return "\n".join(lines) + "\n"


def key_envs_needed(models) -> list[str]:
    out = []
    for m in models:
        info = PROVIDERS.get(judges.provider_of(m))
        if info and info["key_env"] not in out and not judges.is_off(m):
            out.append(info["key_env"])
    return out


def key_status(names, env=None) -> dict:
    """키 존재 여부만 반환한다(값·접두사는 반환하지 않는다). {NAME: 설정됨 N자 | 없음}"""
    env = os.environ if env is None else env
    return {n: (f"설정됨 ({len(env[n])}자)" if env.get(n) else "없음") for n in names}


# ------------------------------------------------------------------ .env 쓰기(ARG_ 이름만, 백업, 다른 줄 보존)
def _is_tracked(path: pathlib.Path) -> bool:
    try:
        r = subprocess.run(["git", "ls-files", "--error-unmatch", str(path)], cwd=str(path.parent), capture_output=True, timeout=5)
        return r.returncode == 0
    except Exception:
        return False


def _under_home(path: pathlib.Path) -> bool:
    try:
        path.resolve().relative_to(pathlib.Path.home().resolve())
        return True
    except Exception:
        return False


def _backup(path: pathlib.Path) -> pathlib.Path | None:
    if not path.exists():
        return None
    b = path.with_name(path.name + ".bak")
    n = 1
    while b.exists():            # 이전 백업을 덮어쓰지 않는다
        n += 1
        b = path.with_name(f"{path.name}.bak.{n}")
    shutil.copy2(path, b)
    return b


def merge_env_text(text: str, updates: dict) -> str:
    """text 의 KEY=VALUE 줄 중 updates 에 있는 키만 갈아 끼우고 나머지 줄(주석·빈 줄·다른 키)은 그대로 둔다. 없는 키는 끝에 추가한다."""
    for k in updates:
        if not k.startswith(ARG_ENV_PREFIX):
            raise ValueError(f"ARG .env 에는 ARG_ 로 시작하는 이름만 쓴다: {k}")
    done, out = set(), []
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        if m and m.group(1) in updates:
            k = m.group(1)
            if k not in done:
                out.append(f"{k}={updates[k]}")
                done.add(k)
            continue                       # 같은 키 중복 줄은 하나로
        out.append(line)
    for k, v in updates.items():
        if k not in done:
            out.append(f"{k}={v}")
    return "\n".join(out).rstrip("\n") + "\n"


def write_env(path, updates: dict) -> dict:
    path = pathlib.Path(path)
    warns = []
    if not _under_home(path):
        warns.append(f"{path} 는 사용자 홈 밖이다. 공용 위치라면 키가 다른 사람에게 보일 수 있다.")
    if path.exists() and _is_tracked(path):
        warns.append(f"{path} 가 git 추적 대상이다. 키가 커밋되지 않도록 추적에서 빼라(.gitignore 에 .env 가 있어야 한다).")
    text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    new = merge_env_text(text, updates)
    backup = _backup(path)
    path.write_text(new, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return {"path": str(path), "backup": str(backup) if backup else None, "warnings": warns, "keys": sorted(updates)}


def write_gateway_keys(path, key_names, env=None) -> dict:
    """게이트웨이용 env 파일에 제공사 키를 쓴다(--write-keys). 값은 현재 환경변수에서만 가져오고 출력하지 않는다. 홈 밖 경로는 거부한다."""
    env = os.environ if env is None else env
    path = pathlib.Path(path)
    if not _under_home(path):
        raise ValueError(f"{path}: 키 파일은 사용자 홈 안에만 쓴다(홈 밖 거부).")
    missing = [n for n in key_names if not env.get(n)]
    present = {n: env[n] for n in key_names if env.get(n)}
    warns = []
    if path.exists() and _is_tracked(path):
        warns.append(f"{path} 가 git 추적 대상이다. 키가 커밋되지 않도록 추적에서 빼라.")
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    out, done = [], set()
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        if m and m.group(1) in present:
            if m.group(1) not in done:
                out.append(f"{m.group(1)}={present[m.group(1)]}")
                done.add(m.group(1))
            continue
        out.append(line)
    for k, v in present.items():
        if k not in done:
            out.append(f"{k}={v}")
    backup = _backup(path)
    path.write_text("\n".join(out).rstrip("\n") + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return {"path": str(path), "backup": str(backup) if backup else None, "written": sorted(present), "missing": missing, "warnings": warns}


# ------------------------------------------------------------------ 연결 점검(모델 호출 없음)
def check_gateway(url, key, models, timeout=5) -> dict:
    """게이트웨이 health 와 모델 목록만 조회한다. 키는 Authorization 헤더로만 쓰고 결과에 넣지 않는다. 예외로 죽지 않는다."""
    url = (url or "").rstrip("/")
    res = {"url": url, "reachable": False, "models_listed": None, "missing_models": [], "errors": []}

    def get(path, auth=False):
        req = urllib.request.Request(url + path, headers={"Authorization": f"Bearer {key}"} if (auth and key) else {})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()

    try:
        st, _ = get("/health/liveliness")
        res["reachable"] = 200 <= st < 300
    except urllib.error.HTTPError as e:
        res["reachable"] = True      # 응답은 왔다(인증 등 다른 문제일 수 있다)
        res["errors"].append(f"health 응답 {e.code}")
    except Exception as e:
        res["errors"].append(f"연결 실패: {type(e).__name__}")
        return res
    try:
        st, body = get("/v1/models", auth=True)
        ids = {d.get("id") for d in json.loads(body).get("data", [])}
        res["models_listed"] = len(ids)
        res["missing_models"] = [m for m in models if not judges.is_off(m) and m not in ids]
    except urllib.error.HTTPError as e:
        res["errors"].append(f"모델 목록 조회 {e.code}" + (" (게이트웨이 키가 없거나 틀렸을 수 있다)" if e.code in (401, 403) else ""))
    except Exception as e:
        res["errors"].append(f"모델 목록 조회 실패: {type(e).__name__}")
    return res


# ------------------------------------------------------------------ 출력
def render_plan(rec, gateway_url, env_path, key_stat) -> str:
    L = ["ARG 설정 계획 (모델 호출 없음, 파일은 --write 를 줄 때만 쓴다)", "",
         f"선택한 제공사: {', '.join(rec['providers']) or '(없음)'}",
         f"  메인 판정: {rec['main']}  (제공사 추정 {judges.provider_of(rec['main'])})",
         f"  교차 판정: {rec['cross']}" + ("" if judges.is_off(rec['cross']) else f"  (제공사 추정 {judges.provider_of(rec['cross'])})"),
         "", "추천 이유:"] + [f"  - {r}" for r in rec["reasons"]]
    for m in (rec["main"], rec["cross"]):
        if not judges.is_off(m):
            n = judges.validation_note(m)
            L.append(f"  [{m}] " + (n if n else "검증 이력 없음(미검증)"))
    if rec["notes"]:
        L += ["", "안내:"] + [f"  - {x}" for x in rec["notes"]]
    if rec["warnings"]:
        L += ["", "경고:"] + [f"  - {x}" for x in rec["warnings"]]
    L += ["", "키 (게이트웨이가 읽는 환경변수 — ARG 는 읽지 않는다):"]
    for n, s in key_stat.items():
        L.append(f"  {n}: {s}")
    L += ["", f"ARG .env({env_path})에 쓸 값 (--write 를 줄 때만 기록):",
          f"  ARG_GATEWAY_URL={gateway_url}", "  ARG_GATEWAY_KEY=(현재 환경변수 값이 있으면 그 값, 값은 출력하지 않는다)",
          f"  ARG_JUDGE={rec['main']}", f"  ARG_CROSS_JUDGE={rec['cross']}", "",
          "다음 명령 예:", f"  arg run --ref head --model <에이전트 모델> --prompt ci_full --judge {rec['main']} --cross-judge {rec['cross']} --out out/head.json",
          "  arg setup --check            # 게이트웨이 연결·모델 목록 점검(모델 호출 없음)",
          "  arg setup --print-gateway-config   # 게이트웨이 model_list 조각 출력"]
    return "\n".join(L)


# ------------------------------------------------------------------ 진입점
def build_env_updates(rec, gateway_url, env=None) -> dict:
    env = os.environ if env is None else env
    up = {"ARG_GATEWAY_URL": gateway_url, "ARG_JUDGE": rec["main"], "ARG_CROSS_JUDGE": rec["cross"]}
    k = env.get("ARG_GATEWAY_KEY")
    if k:
        up["ARG_GATEWAY_KEY"] = k
    return up


def interactive(ask=input, getpass_fn=_getpass.getpass, out=print) -> dict:
    """대화형: 제공사 선택 → 추천 → 확인. 반환: {providers, main, cross, gateway_url, gateway_key(없으면 None), confirm}"""
    names = list(PROVIDERS)
    out("어떤 제공사의 모델을 쓰시겠습니까? (번호를 쉼표로, 예: 1,2)")
    for i, n in enumerate(names, 1):
        out(f"  {i}. {n}")
    raw = ask("선택> ").strip()
    chosen = []
    for tok in raw.split(","):
        tok = tok.strip()
        if tok.isdigit() and 1 <= int(tok) <= len(names):
            chosen.append(names[int(tok) - 1])
        elif tok.lower() in PROVIDERS:
            chosen.append(tok.lower())
    chosen = list(dict.fromkeys(chosen))
    rec = recommend(chosen)
    out("")
    out(f"추천 구성: 메인 {rec['main']}, 교차 {rec['cross']}")
    for r in rec["reasons"]:
        out(f"  - {r}")
    for w in rec["warnings"]:
        out(f"  ! {w}")
    gw = ask(f"게이트웨이 주소 [{ac.gateway_url() or DEFAULT_GATEWAY_URL}]> ").strip() or (ac.gateway_url() or DEFAULT_GATEWAY_URL)
    key = getpass_fn("게이트웨이 접근 키(비워 두면 건너뜀, 화면에 표시되지 않음)> ").strip() or None
    ok = ask("이 구성으로 ARG .env 에 쓸까요? [y/N]> ").strip().lower() in ("y", "yes")
    return {"providers": chosen, "main": rec["main"], "cross": rec["cross"], "gateway_url": gw, "gateway_key": key, "confirm": ok}


def run(a, ask=input, getpass_fn=_getpass.getpass, isatty=None, out=print, env=None) -> int:
    env = os.environ if env is None else env
    isatty = (sys.stdin.isatty() if isatty is None else isatty)
    env_path = pathlib.Path(a.env_file) if a.env_file else ac.REPO / ".env"
    gateway_url = a.gateway_url or ac.gateway_url() or DEFAULT_GATEWAY_URL
    gateway_key = None
    do_write = a.write
    explicit = bool(a.providers or a.main or a.cross or a.check or a.write or a.print_gateway_config or a.write_keys)
    go_interactive = bool(a.interactive or (isatty and not explicit))
    if go_interactive:
        if not isatty:
            print("대화형은 터미널(TTY)에서만 쓸 수 있다. 비대화형은 --providers/--main/--cross 를 주라.", file=sys.stderr)
            return 2
        got = interactive(ask, getpass_fn, out)
        providers, main, cross, gateway_url, gateway_key = got["providers"], got["main"], got["cross"], got["gateway_url"], got["gateway_key"]
        do_write = got["confirm"]
        rec = recommend(providers, main, cross)
    else:
        providers = [p for p in (a.providers or "").split(",") if p.strip()]
        if not providers and not (a.main or a.cross):
            providers = sorted({judges.provider_of(judges.DEFAULT_MAIN), judges.provider_of(judges.DEFAULT_CROSS)})
        rec = recommend(providers, a.main, a.cross)
    models = [rec["main"], rec["cross"]]
    needed = key_envs_needed(models)

    if a.print_gateway_config:
        out(gateway_config(models))
        if not (a.check or a.write or a.write_keys):
            return 0

    out(render_plan(rec, gateway_url, env_path, key_status(needed, env)))

    if a.check:
        r = check_gateway(gateway_url, gateway_key or env.get("ARG_GATEWAY_KEY") or ac.gateway_key(), models)
        out("")
        out("연결 점검 (모델 호출 없음):")
        out(f"  게이트웨이 {r['url']}: " + ("도달 가능" if r["reachable"] else "도달 못 함"))
        if r["models_listed"] is not None:
            out(f"  게이트웨이 모델 {r['models_listed']}개 확인" + (f"; 목록에 없는 모델: {', '.join(r['missing_models'])}" if r["missing_models"] else "; 선택한 모델이 모두 목록에 있다"))
        for e in r["errors"]:
            out(f"  - {e}")
        if not r["reachable"] or r["missing_models"]:
            return 1

    rc = 0
    if do_write:
        up = build_env_updates(rec, gateway_url, env)
        if gateway_key:
            up["ARG_GATEWAY_KEY"] = gateway_key
        try:
            w = write_env(env_path, up)
        except (OSError, ValueError) as e:
            print(f"ARG .env 쓰기 실패: {e}", file=sys.stderr)
            return 2
        out("")
        out(f"쓴 파일: {w['path']} (키 이름: {', '.join(w['keys'])}; 값은 출력하지 않는다)" + (f", 백업 {w['backup']}" if w["backup"] else ""))
        for x in w["warnings"]:
            out(f"  ! {x}")
    elif not (a.check or a.print_gateway_config):
        out("")
        out("(계획만 출력했다. 기록하려면 --write)")

    if a.write_keys:
        if not a.gateway_env:
            print("--write-keys 에는 --gateway-env <경로> 가 필요하다.", file=sys.stderr)
            return 2
        try:
            kw = write_gateway_keys(a.gateway_env, needed, env)
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 2
        out("")
        out(f"게이트웨이 env 파일: {kw['path']} — 쓴 키 이름: {', '.join(kw['written']) or '(없음)'}" + (f"; 현재 환경변수에 없어 건너뜀: {', '.join(kw['missing'])}" if kw["missing"] else "") + "(값은 출력하지 않는다)")
        for x in kw["warnings"]:
            out(f"  ! {x}")
    return rc
