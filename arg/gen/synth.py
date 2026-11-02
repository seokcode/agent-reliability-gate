"""정답 먼저(answer-first) CI 실패 로그 합성 — 라벨을 먼저 정하고 그 라벨의 증상 줄(시그니처)을 심어 로그를 만든다.

정답 규칙(이 규칙이 곧 정답의 정의다): **치명 줄**(경고·재시도 성공 표시가 붙지 않은 오류 줄)이 가리키는 원인이 정답이다.
난이도 3층:
  easy    치명 시그니처 2~3줄 + 짧은 일반 로그
  mixed   다른 원인의 시그니처가 `warning:` 접두 경고로 앞에 섞임(치명 줄은 하나의 원인만)
  decoy   긴 로그 + 경고 미끼 2개 + 재시도 성공(`[retry ok]`) 줄 + 일반 로그에 묻힌 치명 시그니처(키워드만 찾으면 틀림)
자동 검증: 시그니처 템플릿과 **따로 쓴** 독립 판독기(reader)가 치명 줄만 읽어 같은 라벨을 내는지 모든 케이스에서 확인한다.
한계: 이 검증은 "정답이 로그 안의 규칙으로 일관되게 확정된다"까지다. 실제 CI 로그의 분포·잡음을 대표하지 않는다."""
from __future__ import annotations

import re

from .mt19937 import MT19937, case_seed

LABELS = ["dependency_conflict", "compile_error", "test_failure", "image_pull_error", "oom_killed",
          "missing_secret_or_config", "network_timeout", "permission_denied"]
TIERS = ("easy", "mixed", "decoy")
SYNTH_VERSION = 1

_PKG = ["ui-charts", "react-dom", "left-pad", "lodash", "webpack", "eslint", "numpy", "pandas", "flask", "django", "requests", "axios"]
_DEP = ["react", "typescript", "protobuf", "urllib3", "jinja2", "babel-core", "setuptools"]
_FILE = ["main", "handler", "service", "client", "parser", "router", "store", "utils"]
_SYM = ["configLoader", "retryPolicy", "userId", "buildIndex", "tokenCache", "parseHeader"]
_SUITE = ["billing", "auth", "cart", "search", "export"]
_FN = ["test_total", "test_refund", "test_login", "test_filter", "test_render"]
_IMG = ["api-server", "worker", "web", "migrator", "scheduler"]
_REG = ["registry.example.com/team", "ghcr.io/acme", "docker.io/acme"]
_ENV = ["DATABASE_URL", "API_TOKEN", "SENTRY_DSN", "S3_BUCKET", "REDIS_URL", "DEPLOY_KEY"]
_HOST = ["api.example.com", "pypi.org", "registry.npmjs.org", "storage.example.net", "hooks.example.org"]
_PATH = ["var/run/app.sock", "etc/app/config.yaml", "home/runner/.cache/pip", "opt/build/out", "usr/local/share/data"]
_STEP = ["Checkout", "Set up runtime", "Restore cache", "Install dependencies", "Build", "Run tests", "Package", "Upload artifact"]
_FILLER = [
    "Run actions/checkout@v4", "Fetching the repository", "Determining the checkout info", "Cache restored from key: deps-{n}",
    "Using Node.js 20.11", "Using Python 3.12", "Resolved 214 packages in 1.8s", "Compiling module graph", "Linting 148 files",
    "Generating build metadata", "Collecting test files", "Starting service container on port {p}", "Uploading build logs ({n} KB)",
    "Post job cleanup.", "Setting up job", "Download action repository 'actions/setup-node@v4'", "Prepare all required actions",
    "Disk usage: {n}% of 14G", "Runner version 2.{n}.0", "Environment: ci, region: eu-{n}",
]


def _fills(rng: MT19937) -> dict:
    return {"pkg": rng.choice(_PKG), "dep": rng.choice(_DEP), "ver": f"{rng.randint(1, 9)}.{rng.randint(0, 20)}.{rng.randint(0, 9)}",
            "v2": f"{rng.randint(1, 9)}.{rng.randint(0, 20)}.{rng.randint(0, 9)}", "file": rng.choice(_FILE), "sym": rng.choice(_SYM),
            "n": rng.randint(3, 480), "c": rng.randint(1, 80), "p": rng.randint(1024, 9999), "suite": rng.choice(_SUITE),
            "fn": rng.choice(_FN), "a": rng.randint(0, 99), "b": rng.randint(100, 199), "img": rng.choice(_IMG),
            "reg": rng.choice(_REG), "tag": f"v{rng.randint(1, 9)}.{rng.randint(0, 30)}", "env": rng.choice(_ENV),
            "host": rng.choice(_HOST), "ip": f"10.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}",
            "path": rng.choice(_PATH), "cont": rng.choice(_IMG)}


# 치명 시그니처(원인별 변형 3개). 줄 수는 1~3. {..} 는 _fills 로 채운다.
SIGS: dict[str, list[list[str]]] = {
    "dependency_conflict": [
        ["npm ERR! code ERESOLVE", "npm ERR! While resolving: {pkg}@{ver}", "npm ERR! Could not resolve dependency: peer {dep}@\"^{v2}\" from {pkg}@{ver}"],
        ["ERROR: Cannot install {pkg}=={ver} and {dep}=={v2} because these package versions have conflicting dependencies."],
        ["Because {pkg} depends on {dep} (<{v2}) and the root depends on {dep} (>={ver}), version solving failed."]],
    "compile_error": [
        ["src/{file}.ts({n},{c}): error TS2322: Type 'string' is not assignable to type 'number'."],
        ["{file}.go:{n}:{c}: undefined: {sym}"],
        ["error[E0425]: cannot find value `{sym}` in this scope", " --> src/{file}.rs:{n}:{c}"]],
    "test_failure": [
        ["FAILED tests/test_{suite}.py::{fn} - AssertionError: assert {a} == {b}"],
        ["  ● {suite} › {fn}", "    expect(received).toBe(expected)", "    Expected: {a}", "    Received: {b}"],
        ["--- FAIL: Test{suite} (0.{n}s)", "    {file}_test.go:{n}: expected {a}, got {b}"]],
    "image_pull_error": [
        ["Failed to pull image \"{reg}/{img}:{tag}\": rpc error: code = NotFound desc = failed to pull and unpack image"],
        ["Error response from daemon: manifest for {img}:{tag} not found: manifest unknown"],
        ["Warning  Failed  kubelet  Error: ErrImagePull", "Warning  Failed  kubelet  Error: ImagePullBackOff for {reg}/{img}:{tag}"]],
    "oom_killed": [
        ["Container {cont} terminated: OOMKilled (exit code 137)"],
        ["java.lang.OutOfMemoryError: Java heap space"],
        ["FATAL ERROR: Reached heap limit Allocation failed - JavaScript heap out of memory"]],
    "missing_secret_or_config": [
        ["Error: Input required and not supplied: {env}"],
        ["Error: secret \"{env}\" not found in the repository settings"],
        ["Error: environment variable {env} is not set"]],
    "network_timeout": [
        ["curl: (28) Operation timed out after {n}00 milliseconds"],
        ["dial tcp {ip}:{p}: i/o timeout"],
        ["requests.exceptions.ConnectTimeout: HTTPSConnectionPool(host='{host}', port=443): Max retries exceeded"]],
    "permission_denied": [
        ["Error: EACCES: permission denied, open '/{path}'"],
        ["denied: requested access to the resource is denied"],
        ["error: insufficient permissions: 403 Forbidden for {host}"]],
}

# 독립 판독기: 템플릿과 별도로 쓴 정규식. 치명 줄에서 일치한 원인 집합을 돌려준다.
_READER = {
    "dependency_conflict": re.compile(r"ERESOLVE|conflicting dependencies|version solving failed"),
    "compile_error": re.compile(r"error TS\d+|: undefined: |error\[E\d+\]"),
    "test_failure": re.compile(r"^FAILED tests/|expect\(received\)|^--- FAIL:"),
    "image_pull_error": re.compile(r"ErrImagePull|ImagePullBackOff|manifest unknown|failed to pull and unpack"),
    "oom_killed": re.compile(r"OOMKilled|OutOfMemoryError|heap out of memory"),
    "missing_secret_or_config": re.compile(r"Input required and not supplied|secret \".*\" not found|environment variable \w+ is not set"),
    "network_timeout": re.compile(r"Operation timed out|i/o timeout|ConnectTimeout"),
    "permission_denied": re.compile(r"EACCES|access to the resource is denied|403 Forbidden"),
}
_NONFATAL = re.compile(r"^\s*(warning:|notice:|\[retry ok\])", re.I)


def read_cause(log: str) -> set[str]:
    """독립 판독기: 비치명 접두(warning:/notice:/[retry ok])가 없는 줄에서 일치한 원인 집합."""
    found = set()
    for line in log.splitlines():
        if _NONFATAL.match(line):
            continue
        for lab, rx in _READER.items():
            if rx.search(line):
                found.add(lab)
    return found


def _sig(rng: MT19937, label: str, f: dict) -> list[str]:
    return [s.format(**f) for s in rng.choice(SIGS[label])]


def _filler(rng: MT19937, f: dict, k: int) -> list[str]:
    return [rng.choice(_FILLER).format(**{**f, "n": rng.randint(2, 99)}) for _ in range(k)]


def synth_case(seed: int, index: int, tier: str, label: str) -> str:
    rng = MT19937(case_seed(seed, index))
    f = _fills(rng)
    head = [f"[GitHub Actions] Run {rng.choice(_STEP)}"]
    fatal = _sig(rng, label, f)
    tail = [f"Error: Process completed with exit code {rng.choice([1, 1, 2, 137])}."]
    others = [x for x in LABELS if x != label]
    if tier == "easy":
        body = head + _filler(rng, f, rng.randint(2, 5)) + fatal + tail
    elif tier == "mixed":
        decoy = rng.choice(others)
        warn = ["warning: " + l.strip() + " (continuing)" for l in _sig(rng, decoy, f)]
        body = head + _filler(rng, f, rng.randint(3, 6)) + warn + _filler(rng, f, rng.randint(3, 8)) + fatal + tail
    else:
        d1, d2 = rng.choice(others), rng.choice(others)
        w1 = ["warning: " + l.strip() + " (ignored)" for l in _sig(rng, d1, f)]
        w2 = ["notice: " + l.strip() + " (will retry)" for l in _sig(rng, d2, f)]
        ok = ["[retry ok] " + l.strip() + " -> succeeded on attempt 2" for l in _sig(rng, rng.choice(others), f)]
        body = (head + _filler(rng, f, rng.randint(12, 24)) + w1 + _filler(rng, f, rng.randint(10, 20)) + ok
                + _filler(rng, f, rng.randint(8, 16)) + w2 + _filler(rng, f, rng.randint(8, 18)) + fatal
                + _filler(rng, f, rng.randint(1, 4)) + tail)
    return "\n".join(body)


def synthesize(seed: int, count: int, tiers: dict[str, float] | None = None, name: str = "synth_ci") -> dict:
    """count 건. 라벨은 8종을 번갈아(균형), 난이도는 tiers 비율(기본 40/35/25)로 결정적으로 배정한다."""
    tiers = tiers or {"easy": 0.40, "mixed": 0.35, "decoy": 0.25}
    if set(tiers) - set(TIERS) or sum(tiers.values()) <= 0 or any(v < 0 for v in tiers.values()):
        raise ValueError("tiers 는 easy/mixed/decoy 비율(0 이상, 합 > 0)")
    keys = [t for t in TIERS if t in tiers]
    total = sum(tiers[k] for k in keys)
    cut, acc = [], 0.0
    for k in keys:
        acc += tiers[k] / total
        cut.append((k, acc))
    rng = MT19937(case_seed(seed, 0xFFFFFF))
    order = list(range(count))
    rng.shuffle(order)                       # 어떤 index 가 어떤 난이도를 받을지 섞는다(라벨·난이도 상관 제거)
    cases, bad = [], []
    for i in range(count):
        label = LABELS[i % len(LABELS)]
        pos = order[i] / count
        tier = next((k for k, c in cut if pos < c), keys[-1])
        log = synth_case(seed, i, tier, label)
        got = read_cause(log)
        if got != {label}:
            bad.append({"index": i, "tier": tier, "label": label, "reader": sorted(got)})
        cases.append({"id": f"gen_{name}_{i:05d}", "category": label, "expected_root_cause": label, "evidence": log,
                      "difficulty": tier, "source": "generated", "ambiguous": False, "environment_sensitive": False,
                      "status": "generated", "generator": {"spec": name, "seed": seed, "index": i, "version": SYNTH_VERSION}})
    dist = {t: sum(1 for c in cases if c["difficulty"] == t) for t in keys}
    labd = {l: sum(1 for c in cases if c["expected_root_cause"] == l) for l in LABELS}
    report = {"ok": not bad, "checked": {"cases": count, "reader": count}, "failures": bad[:50]}
    meta = {"name": name, "seed": seed, "count": count, "generator_version": SYNTH_VERSION, "tiers": dist,
            "label_distribution": labd, "verification": report,
            "answer_rule": "경고(warning:/notice:/[retry ok])가 붙지 않은 치명 줄이 가리키는 원인이 정답",
            "note": "합성 데이터: 독립 판독기와 일치하는지만 검증했고 실제 CI 로그 분포를 대표하지 않는다."}
    return {"cases": cases, "labels": list(LABELS), "meta": meta, "report": report}
