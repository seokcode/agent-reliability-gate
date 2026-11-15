"""정답 먼저(answer-first) CI 실패 로그 합성 — 라벨을 먼저 정하고 그 라벨의 증상 줄(시그니처)을 심어 로그를 만든다.

정답 규칙(이 규칙이 곧 정답의 정의다): **치명 줄**(경고·재시도 성공 표시가 붙지 않은 오류 줄)이 가리키는 원인이 정답이다.
난이도 3층:
  easy    치명 시그니처 2~3줄 + 짧은 일반 로그
  mixed   다른 원인의 시그니처가 `warning:` 접두 경고로 앞에 섞임(치명 줄은 하나의 원인만)
  decoy   긴 로그 + 경고 미끼 2개 + 재시도 성공(`[retry ok]`) 줄 + 일반 로그에 묻힌 치명 시그니처(키워드만 찾으면 틀림)
자동 검증: 시그니처 템플릿과 **따로 쓴** 독립 판독기(reader)가 치명 줄만 읽어 같은 라벨을 내는지 모든 케이스에서 확인한다.
한계: 이 검증은 "정답이 로그 안의 규칙으로 일관되게 확정된다"까지다. 실제 CI 로그의 분포·잡음을 대표하지 않는다.

버전(#207): **v1**(기본)은 라벨 8종이고 같은 시드면 항상 같은 케이스다(승인된 데이터셋의 지문을 보존한다 — 바꾸지 않는다).
**v2**(`--synth-version 2`)는 정식 라벨 `unsupported`(버전·이미지·플랫폼·형식 자체를 버림/지원 종료)와 `other`(검사 도구의 의도적 실패,
이전 단계 산출물 없음)를 더하고, 경계 쌍(401 ↔ 403, 레지스트리 인증, `denied` 함정)의 시그니처를 늘린다. v2 의 `other` 정의는 작성자의 가정이며 팀 확정이 필요하다."""
from __future__ import annotations

import re

from .mt19937 import MT19937, case_seed

LABELS = ["dependency_conflict", "compile_error", "test_failure", "image_pull_error", "oom_killed",
          "missing_secret_or_config", "network_timeout", "permission_denied"]
LABELS_V2 = LABELS + ["unsupported", "other"]
TIERS = ("easy", "mixed", "decoy")
SYNTH_VERSION = 1            # 기본(하위 호환). 바꾸면 기존 시드의 케이스와 데이터셋 지문이 달라진다.
SYNTH_VERSION_LATEST = 2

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


def _fills_v2(rng: MT19937) -> dict:
    """v2 전용 채움값. v1 의 난수 수열을 건드리지 않으려고 _fills 와 따로 두고 v2 에서만, _fills 뒤에 호출한다."""
    return {"pyver": rng.choice(["3.6", "3.7", "3.8", "3.9.x"]), "osver": rng.choice(["24.04", "26.04", "26.10"]),
            "nodever": rng.choice(["14", "16", "18"]), "art": rng.choice(["bench-report", "coverage-html", "build-output", "test-results"]),
            "nfmt": rng.randint(2, 40), "okn": rng.randint(10, 300), "vulns": rng.randint(1, 60)}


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

# v2(#207): 정식 라벨 unsupported·other 를 더하고, 경계 쌍(같은 겉모습·다른 정답)의 시그니처를 늘린다.
#  - 자격 증명이 없음·틀림·만료(401) → missing_secret_or_config / 자격 증명은 인정되나 권한 모자람(403) → permission_denied
#  - 요청한 것 자체를 지원하지 않음(denied 라는 단어가 있어도) → unsupported
#  - 검사 도구가 의도적으로 실패하거나 이전 단계 산출물이 없음 → other (이 정의는 작성자의 가정, 팀 확정 필요)
SIGS_V2: dict[str, list[list[str]]] = {
    **SIGS,
    "missing_secret_or_config": SIGS["missing_secret_or_config"] + [
        ["HTTPError: 401 Unauthorized from https://{host}/legacy/", "         Invalid or non-existent authentication information."],
        ["##[error]Bad credentials - https://docs.github.com/rest"],
        ["Error response from daemon: Get \"https://{host}/v2/\": unauthorized: personal access token is expired"],
        ["Error response from daemon: Head \"https://{host}/v2/{img}/manifests/{tag}\": unauthorized: authentication required"]],
    "permission_denied": SIGS["permission_denied"] + [
        ["HTTPError: 403 Forbidden from https://{host}/legacy/", "         The user 'ci-bot' isn't allowed to upload to project '{pkg}'."],
        ["##[error]HttpError: Resource not accessible by integration"],
        ["denied: User: arn:aws:sts::***:assumed-role/ci/push is not authorized to perform: ecr:InitiateLayerUpload on resource: repository/{img}"],
        ["401 Unauthorized: access token has insufficient scopes"]],
    "unsupported": [
        ["##[error]The version '{pyver}' with architecture 'x64' was not found for Ubuntu {osver}."],
        ["#14 ERROR: failed to push {reg}/{img}:{tag}: denied: unsupported manifest media type application/vnd.oci.image.index.v1+json"],
        ["Error response from daemon: Docker Image Format v1 and Docker Image manifest version 2, schema 1 support is disabled."],
        ["Error: Found invalid or discontinued Node.js Version: \"{nodever}.x\". Please set Node.js Version to 26.x in your Project Settings"]],
    "other": [
        ["Would reformat: src/{file}.py", "{nfmt} files would be reformatted, {okn} files already formatted"],
        ["{vulns} vulnerabilities found", "Severity: 5 low | 19 moderate | 13 high"],
        ["[FAIL] please run 'make reviewable' to include all changes"],
        ["##[error]Unable to download artifact(s): Artifact not found for name: {art}"]],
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

# v2 판독기: v1 규칙을 그대로 두고 새 시그니처만 더한다. 401 과 403 을 가르려고 401 쪽은 "HTTPError: 401 Unauthorized" 처럼 구체적으로 쓴다.
_READER_V2 = {
    **_READER,
    "missing_secret_or_config": re.compile(_READER["missing_secret_or_config"].pattern
                                           + r"|HTTPError: 401 Unauthorized|Bad credentials|personal access token is expired|authentication required"),
    "permission_denied": re.compile(_READER["permission_denied"].pattern
                                    + r"|isn't allowed to upload|Resource not accessible|not authorized to perform|insufficient scopes"),
    "unsupported": re.compile(r"was not found for Ubuntu|unsupported manifest media type|schema 1 support is disabled|discontinued Node\.js"),
    "other": re.compile(r"would be reformatted|vulnerabilities found|please run '.*' to include all changes|Artifact not found for name"),
}


def read_cause(log: str, version: int = 1) -> set[str]:
    """독립 판독기: 비치명 접두(warning:/notice:/[retry ok])가 없는 줄에서 일치한 원인 집합. version 2 는 새 라벨까지 읽는다."""
    reader = _READER_V2 if version == 2 else _READER
    found = set()
    for line in log.splitlines():
        if _NONFATAL.match(line):
            continue
        for lab, rx in reader.items():
            if rx.search(line):
                found.add(lab)
    return found


def _sig(rng: MT19937, label: str, f: dict, sigs: dict | None = None) -> list[str]:
    return [s.format(**f) for s in rng.choice((sigs or SIGS)[label])]


def _filler(rng: MT19937, f: dict, k: int) -> list[str]:
    return [rng.choice(_FILLER).format(**{**f, "n": rng.randint(2, 99)}) for _ in range(k)]


def synth_case(seed: int, index: int, tier: str, label: str, version: int = 1) -> str:
    rng = MT19937(case_seed(seed, index))
    f = _fills(rng)
    if version == 2:
        f.update(_fills_v2(rng))          # v1 의 난수 수열은 그대로 두고 v2 에서만 뒤에 더 뽑는다
    sigs = SIGS_V2 if version == 2 else SIGS
    head = [f"[GitHub Actions] Run {rng.choice(_STEP)}"]
    fatal = _sig(rng, label, f, sigs)
    tail = [f"Error: Process completed with exit code {rng.choice([1, 1, 2, 137])}."]
    others = [x for x in (LABELS_V2 if version == 2 else LABELS) if x != label]
    if tier == "easy":
        body = head + _filler(rng, f, rng.randint(2, 5)) + fatal + tail
    elif tier == "mixed":
        decoy = rng.choice(others)
        warn = ["warning: " + l.strip() + " (continuing)" for l in _sig(rng, decoy, f, sigs)]
        body = head + _filler(rng, f, rng.randint(3, 6)) + warn + _filler(rng, f, rng.randint(3, 8)) + fatal + tail
    else:
        d1, d2 = rng.choice(others), rng.choice(others)
        w1 = ["warning: " + l.strip() + " (ignored)" for l in _sig(rng, d1, f, sigs)]
        w2 = ["notice: " + l.strip() + " (will retry)" for l in _sig(rng, d2, f, sigs)]
        ok = ["[retry ok] " + l.strip() + " -> succeeded on attempt 2" for l in _sig(rng, rng.choice(others), f, sigs)]
        body = (head + _filler(rng, f, rng.randint(12, 24)) + w1 + _filler(rng, f, rng.randint(10, 20)) + ok
                + _filler(rng, f, rng.randint(8, 16)) + w2 + _filler(rng, f, rng.randint(8, 18)) + fatal
                + _filler(rng, f, rng.randint(1, 4)) + tail)
    return "\n".join(body)


def synthesize(seed: int, count: int, tiers: dict[str, float] | None = None, name: str = "synth_ci", version: int = SYNTH_VERSION) -> dict:
    """count 건. 라벨은 v1 은 8종, v2 는 10종(unsupported·other 추가)을 번갈아(균형), 난이도는 tiers 비율(기본 40/35/25)로 결정적으로 배정한다."""
    if version not in (1, 2):
        raise ValueError("synth 버전은 1 또는 2")
    labels_all = LABELS_V2 if version == 2 else LABELS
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
        label = labels_all[i % len(labels_all)]
        pos = order[i] / count
        tier = next((k for k, c in cut if pos < c), keys[-1])
        log = synth_case(seed, i, tier, label, version) if version == 2 else synth_case(seed, i, tier, label)
        got = read_cause(log, version) if version == 2 else read_cause(log)
        if got != {label}:
            bad.append({"index": i, "tier": tier, "label": label, "reader": sorted(got)})
        cases.append({"id": f"gen_{name}_{i:05d}", "category": label, "expected_root_cause": label, "evidence": log,
                      "difficulty": tier, "source": "generated", "ambiguous": False, "environment_sensitive": False,
                      "status": "generated", "generator": {"spec": name, "seed": seed, "index": i, "version": version}})
    dist = {t: sum(1 for c in cases if c["difficulty"] == t) for t in keys}
    labd = {l: sum(1 for c in cases if c["expected_root_cause"] == l) for l in labels_all}
    report = {"ok": not bad, "checked": {"cases": count, "reader": count}, "failures": bad[:50]}
    meta = {"name": name, "seed": seed, "count": count, "generator_version": version, "tiers": dist,
            "label_distribution": labd, "verification": report,
            "answer_rule": "경고(warning:/notice:/[retry ok])가 붙지 않은 치명 줄이 가리키는 원인이 정답",
            "note": "합성 데이터: 독립 판독기와 일치하는지만 검증했고 실제 CI 로그 분포를 대표하지 않는다."}
    return {"cases": cases, "labels": list(labels_all), "meta": meta, "report": report}
