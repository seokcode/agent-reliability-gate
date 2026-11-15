"""취약점 스캐너 어댑터(T1, 이슈 #150) — 스캐너(지금은 Trivy)가 낸 JSON 보고서를 읽어 정규화하고, base/head 의 **변화**로 판정한다.

설계 원칙
- 스캐너는 ARG 에 들어 있지 않다. 외부 도구를 **명시한 경로로** 실행하거나(`arg scan`), 이미 만든 보고서를 읽는다(`arg scan-compare`). 어느 쪽이든 이 모듈은 보고서의
  필드(SchemaVersion 2: Results[].{Target, Class, Type, Packages, Vulnerabilities[]})만 믿는다 — 스캐너를 바꿔도 `load_report` 한 곳만 고치면 된다.
- 판정 대상은 점수가 아니라 **PR 이 만든 변화**다: 새로 생긴 취약점(심각도별), 없어진 취약점. 이미 있던 취약점은 PR 책임이 아니다.
- **스캐너가 무엇을 보지 못했는지**를 판정에 반영한다(모르면 통과시키지 않는다): 의존성 파일을 인식하지 못함, 기대한 생태계가 빠짐, 스캐너 버전·취약점 DB 시점이
  base 와 head 에서 다름(DB 가 갱신되면 코드가 같아도 건수가 달라져 PR 때문인지 알 수 없다) -> `not_ready`.

장기 구상(Trivy 를 실제로 돌려 확인한 구조를 ARG 가 직접 구현하는 길): 패키지 목록 추출(OS 패키지 DB 또는 잠금 파일) -> 패키지 식별자(PURL) -> 어드바이저리 DB
(예: GitHub Security Advisory)와 생태계·버전 범위로 대조 -> 수정 버전·심각도. 이 모듈의 정규화 형식이 그 구현의 출력 형식 역할도 한다.
한계: 알려진 취약점 DB 에 있는 것만 본다. 도달 가능성(실제로 악용되는가)은 판단하지 않는다. 같은 보고서도 DB 시점이 다르면 건수가 달라진다."""
from __future__ import annotations

import hashlib
import io
import json
import os
import pathlib
import re
import subprocess
import tarfile
import zipfile
from typing import Any

SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN")
RANK = {s: i for i, s in enumerate(SEVERITIES)}
# 잠금 파일 중 스캐너가 기본 이름으로 인식하는 것(Trivy 의 pip 는 requirements.txt, npm 은 package-lock.json 등). 이름이 다르면 못 본다 — 11/3 우리 requirements.lock 이 그랬다.
DEFAULT_FILE_PATTERNS = ["pip:requirements.*\\.lock"]
_LOCK_HINT = re.compile(r"(?i)(^requirements.*\.(txt|lock)$|\.lock$|^package-lock\.json$|^pnpm-lock\.yaml$|^go\.sum$|^pom\.xml$)")
_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".tox"}


class ScanError(ValueError):
    pass


# ------------------------------------------------------------------ 스캐너 배포본 검증 (#181)
# Trivy 는 v0.68.1 부터 릴리스 파일마다 sigstore 번들(<파일>.sigstore.json)을 붙인다. 서명 주체는 릴리스 워크플로 하나로 정확히 고정한다
# (https://trivy.dev/docs/latest/getting-started/signature-verification/, 2026-11-15 확인).
TRIVY_SIGNER = "https://github.com/aquasecurity/trivy/.github/workflows/reusable-release.yaml@refs/tags/{tag}"
SIGSTORE_ISSUER = "https://token.actions.githubusercontent.com"
_TAG = re.compile(r"^v?(\d+\.\d+\.\d+)$")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _binary_in_archive(data: bytes, name: str) -> tuple[str, bytes]:
    """릴리스 아카이브(메모리의 바이트) 안의 trivy 실행 파일 (이름, 내용). 디스크에 풀지 않는다."""
    names = ("trivy", "trivy.exe")
    buf = io.BytesIO(data)
    if zipfile.is_zipfile(buf):
        with zipfile.ZipFile(buf) as zf:
            for n in zf.namelist():
                if pathlib.PurePosixPath(n).name in names:
                    return pathlib.PurePosixPath(n).name, zf.read(n)
    else:
        buf.seek(0)
        with tarfile.open(fileobj=buf) as tf:
            for m in tf.getmembers():
                if m.isfile() and pathlib.PurePosixPath(m.name).name in names:
                    return pathlib.PurePosixPath(m.name).name, tf.extractfile(m).read()
    raise ScanError(f"아카이브에서 trivy 실행 파일을 찾지 못했다: {name}")


def verify_scanner_release(asset: str, bundle: str, version: str, scanner: str, workdir: str, cosign: str = "cosign", timeout: int = 120) -> dict:
    """릴리스 아카이브의 sigstore 서명을 cosign 으로 검증하고, 실행할 스캐너가 그 아카이브 안의 실행 파일과 같은지(sha256) 확인한다.

    검증과 실행 사이의 바꿔치기(TOCTOU)를 막으려고 아카이브를 **한 번만** 메모리로 읽는다. cosign 은 그 바이트를 비공개 작업 폴더(workdir,
    호출자가 만들고 지운다)에 쓴 사본을 검증하고, 같은 바이트에서 꺼낸 실행 파일을 workdir 에 0500 으로 써 둔다 — 호출자는 `executable` 만 실행한다.
    반환: {verified, version, signer, asset_sha256, reason, executable(검증됐을 때만)}. 어느 단계든 실패하면 verified=False(모르면 통과시키지 않는다)."""
    m = _TAG.match(version or "")
    if not m:
        raise ScanError(f"스캐너 버전은 릴리스 태그(v0.76.1 형식)여야 한다: {version!r}")
    ver = m.group(1)
    signer = TRIVY_SIGNER.format(tag=f"v{ver}")
    out = {"verified": False, "version": ver, "signer": signer, "method": "cosign verify-blob (sigstore bundle)",
           "asset": pathlib.Path(asset).name, "asset_sha256": None, "reason": None}
    wd = pathlib.Path(workdir)
    try:
        data = pathlib.Path(asset).read_bytes()
        out["asset_sha256"] = _sha256(data)
        bundle_copy = wd / "bundle.sigstore.json"
        bundle_copy.write_bytes(pathlib.Path(bundle).read_bytes())
        asset_copy = wd / "asset.bin"
        asset_copy.write_bytes(data)
    except OSError as e:
        out["reason"] = f"배포본·서명 번들을 읽지 못했다: {e}"
        return out
    # 절대 경로만 넘긴다('-' 로 시작하는 이름이 cosign 플래그로 읽히지 않게)
    argv = [cosign, "verify-blob", str(asset_copy.resolve()), "--bundle", str(bundle_copy.resolve()),
            "--certificate-identity", signer, "--certificate-oidc-issuer", SIGSTORE_ISSUER]
    try:
        p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        out["reason"] = f"cosign 을 실행하지 못했다(설치 필요): {e}"
        return out
    if p.returncode != 0:
        out["reason"] = f"서명 검증 실패(cosign 종료 코드 {p.returncode}): {((p.stderr or '') + (p.stdout or '')).strip()[-300:]}"
        return out
    try:
        exe_name, inner = _binary_in_archive(data, out["asset"])
        actual = pathlib.Path(scanner).read_bytes()
    except Exception as e:   # 손상된 아카이브(zlib·lzma·EOF 등)도 실패로 처리한다
        out["reason"] = f"실행할 스캐너와 서명된 배포본을 대조하지 못했다: {type(e).__name__}: {e}"
        return out
    if _sha256(inner) != _sha256(actual):
        out["reason"] = "실행할 스캐너가 서명된 배포본 안의 실행 파일과 다르다(sha256 불일치)"
        return out
    exe = wd / exe_name
    exe.write_bytes(inner)
    os.chmod(exe, 0o500)
    out["verified"] = True
    out["executable"] = str(exe)
    return out


# ------------------------------------------------------------------ 보고서 읽기
def load_report(src: Any) -> dict:
    """Trivy JSON(SchemaVersion 2) -> 정규화한 dict. src 는 경로 또는 이미 읽은 dict."""
    if isinstance(src, (str, pathlib.Path)):
        try:
            d = json.loads(pathlib.Path(src).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise ScanError(f"보고서를 읽을 수 없다: {src} ({e})") from None
    else:
        d = src
    if not isinstance(d, dict) or d.get("SchemaVersion") != 2 or "ArtifactName" not in d:
        raise ScanError("Trivy JSON 보고서(SchemaVersion 2)가 아니다")
    targets = []
    for r in d.get("Results") or []:
        vulns = []
        for v in r.get("Vulnerabilities") or []:
            sev = str(v.get("Severity") or "UNKNOWN").upper()
            vulns.append({"id": v.get("VulnerabilityID"), "package": v.get("PkgName"), "installed": v.get("InstalledVersion"),
                          "fixed": v.get("FixedVersion") or None, "severity": sev if sev in RANK else "UNKNOWN", "status": v.get("Status"),
                          "title": (v.get("Title") or "")[:140], "source": (v.get("DataSource") or {}).get("ID")})
        pkgs = [{"name": p.get("Name"), "version": p.get("Version"), "purl": (p.get("Identifier") or {}).get("PURL")} for p in r.get("Packages") or []]
        targets.append({"target": r.get("Target"), "class": r.get("Class"), "type": r.get("Type"), "packages": pkgs, "vulnerabilities": vulns})
    arg_meta = d.get("_arg") or {}
    rep = {"scanner": {"name": "trivy", "version": (d.get("Trivy") or {}).get("Version"), "verification": arg_meta.get("scanner_verification")},
           "created_at": d.get("CreatedAt"),
           "artifact": {"name": d.get("ArtifactName"), "type": d.get("ArtifactType")}, "db": arg_meta.get("db"),
           "unscanned_files": arg_meta.get("unscanned_files") or [], "targets": targets}
    rep["coverage"] = {"ecosystems": sorted({t["type"] for t in targets if t["type"]}), "targets": len(targets),
                       "packages": sum(len(t["packages"]) for t in targets)}
    return rep


def vulns(rep: dict, only_fixed: bool = False) -> list[dict]:
    out = []
    for t in rep["targets"]:
        for v in t["vulnerabilities"]:
            if only_fixed and not v["fixed"]:
                continue
            out.append(dict(v, target=t["target"], ecosystem=t["type"]))
    return out


def summarize(rep: dict, only_fixed: bool = False) -> dict:
    vs = vulns(rep, only_fixed)
    by = {s: sum(1 for v in vs if v["severity"] == s) for s in SEVERITIES}
    return {"total": len(vs), "by_severity": by, "fixable": sum(1 for v in vs if v["fixed"]), "packages": rep["coverage"]["packages"],
            "ecosystems": rep["coverage"]["ecosystems"]}


def _key(v):
    return (v["id"], v["package"], v["ecosystem"])


# ------------------------------------------------------------------ 비교·판정
def compare(base: dict, head: dict, fail_on: str = "CRITICAL", warn_on: str = "HIGH", only_fixed: bool = False,
            expect: list[str] | None = None, allow_db_drift: bool = False, require_verified_scanner: bool = False) -> dict:
    for name, val in (("fail_on", fail_on), ("warn_on", warn_on)):
        if val not in RANK:
            raise ScanError(f"{name} 은 {SEVERITIES} 중 하나")
    bv, hv = {_key(v): v for v in vulns(base, only_fixed)}, {_key(v): v for v in vulns(head, only_fixed)}
    new = sorted((hv[k] for k in hv.keys() - bv.keys()), key=lambda v: (RANK[v["severity"]], v["id"] or ""))
    resolved = sorted((bv[k] for k in bv.keys() - hv.keys()), key=lambda v: (RANK[v["severity"]], v["id"] or ""))
    cnt = lambda xs: {s: sum(1 for v in xs if v["severity"] == s) for s in SEVERITIES}
    notes, blockers = [], []

    # 비교 가능성: 스캐너·DB 시점이 같아야 건수 변화가 PR 때문이라고 말할 수 있다
    bs, hs = base["scanner"].get("version"), head["scanner"].get("version")
    if bs != hs:
        notes.append(f"스캐너 버전이 다르다({bs} vs {hs}) — 탐지 범위가 달라질 수 있다")
        blockers.append("스캐너 버전 불일치")
    bd, hd = (base.get("db") or {}).get("updated_at"), (head.get("db") or {}).get("updated_at")
    if bd is None or hd is None:
        notes.append("취약점 DB 시점을 알 수 없다 — `arg scan` 으로 만든 보고서가 아니면 DB 시점이 기록되지 않는다")
        if not allow_db_drift:
            blockers.append("DB 시점 미상")
    elif bd != hd:
        notes.append(f"취약점 DB 시점이 다르다({bd} vs {hd}) — 코드가 같아도 건수가 달라지므로 새 취약점이 PR 때문인지 알 수 없다")
        if not allow_db_drift:
            blockers.append("DB 시점 불일치")

    # 스캐너 배포본 서명(#181): 요구하면, 양쪽 모두 검증됐고 검증한 버전이 보고서의 스캐너 버전과 같아야 한다
    if require_verified_scanner:
        for side, rep in (("base", base), ("head", head)):
            v = rep["scanner"].get("verification") or {}
            if not v.get("verified"):
                notes.append(f"{side}: 스캐너 배포본 서명을 검증하지 않았다 — {v.get('reason') or '검증 기록 없음'}")
                blockers.append("스캐너 서명 미검증")
            elif v.get("version") != rep["scanner"].get("version"):
                notes.append(f"{side}: 서명을 검증한 버전({v.get('version')})과 보고서의 스캐너 버전({rep['scanner'].get('version')})이 다르다")
                blockers.append("스캐너 서명 버전 불일치")

    # 커버리지: 스캐너가 보지 못한 것
    be, he = set(base["coverage"]["ecosystems"]), set(head["coverage"]["ecosystems"])
    if be - he:
        notes.append(f"head 에서 스캔되지 않은 생태계: {sorted(be - he)} (base 에는 있었다)")
        blockers.append("head 커버리지 감소")
    missing = sorted(set(expect or []) - he)
    if missing:
        notes.append(f"기대한 생태계를 스캐너가 보지 못했다: {missing}")
        blockers.append("기대 생태계 누락")
    for side, rep in (("base", base), ("head", head)):
        if rep["unscanned_files"]:
            notes.append(f"{side}: 스캐너가 인식하지 못한 의존성 파일 {rep['unscanned_files'][:5]} — 이 파일들의 취약점은 보지 못했다(`--file-patterns` 로 이름을 알려 줄 것)")
            if side == "head":
                blockers.append("의존성 파일 미인식")
    if head["coverage"]["packages"] == 0:
        notes.append("head 에서 스캔된 패키지가 0개다 — 취약점이 없다는 뜻이 아니라 아무것도 보지 못했다는 뜻이다")
        blockers.append("스캔된 패키지 없음")

    new_ge = lambda sev: sum(1 for v in new if RANK[v["severity"]] <= RANK[sev])
    if blockers:
        decision = "not_ready"
    elif new_ge(fail_on):
        decision = "fail"
    elif new_ge(warn_on):
        decision = "warn"
    else:
        decision = "pass"
    reasons = []
    if new_ge(fail_on):
        reasons.append(f"{fail_on} 이상의 새 취약점 {new_ge(fail_on)}건")
    elif new_ge(warn_on):
        reasons.append(f"{warn_on} 이상의 새 취약점 {new_ge(warn_on)}건")
    reasons += [f"점검 불가: {b}" for b in blockers]
    return {"schema_version": "0.1-draft", "decision": decision, "reasons": reasons, "policy": {"fail_on": fail_on, "warn_on": warn_on, "only_fixed": only_fixed},
            "base": {"summary": summarize(base, only_fixed), "scanner": base["scanner"], "db": base.get("db")},
            "head": {"summary": summarize(head, only_fixed), "scanner": head["scanner"], "db": head.get("db")},
            "delta": {"new": new, "resolved": resolved, "new_by_severity": cnt(new), "resolved_by_severity": cnt(resolved)},
            "comparability": {"ok": not blockers, "notes": notes}}


def markdown(res: dict, max_rows: int = 8) -> str:
    d, b, h = res["delta"], res["base"]["summary"], res["head"]["summary"]
    tag = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "not_ready": "NOT READY"}[res["decision"]]
    L = ["**Agent Reliability Gate · 의존성·이미지 취약점 변화**", "",
         f"**판정 {tag}** · 정책: {res['policy']['fail_on']} 이상 새 취약점이면 FAIL, {res['policy']['warn_on']} 이상이면 WARN" + (" · 수정 버전이 있는 것만 센다" if res["policy"]["only_fixed"] else ""),
         "", "| | base | head | 새로 생김 | 없어짐 |", "|---|---|---|---|---|"]
    for s in SEVERITIES:
        if b["by_severity"][s] or h["by_severity"][s] or d["new_by_severity"][s] or d["resolved_by_severity"][s]:
            L.append(f"| {s} | {b['by_severity'][s]} | {h['by_severity'][s]} | {d['new_by_severity'][s]} | {d['resolved_by_severity'][s]} |")
    L.append(f"| 합계 | {b['total']} | {h['total']} | {len(d['new'])} | {len(d['resolved'])} |")
    L += ["", f"스캔한 패키지: base {b['packages']}개 · head {h['packages']}개 · 생태계 {', '.join(h['ecosystems']) or '없음'}"]
    if d["new"]:
        L += ["", "**새로 생긴 취약점**"] + [f"- [{v['severity']}] `{v['id']}` {v['package']} {v['installed']}" + (f" → 수정 {v['fixed']}" if v["fixed"] else " (수정 버전 없음)") for v in d["new"][:max_rows]]
        if len(d["new"]) > max_rows:
            L.append(f"- … 외 {len(d['new']) - max_rows}건")
    if res["reasons"]:
        L += ["", "**사유**"] + [f"- {r}" for r in res["reasons"]]
    if res["comparability"]["notes"]:
        L += ["", "**주의(스캐너가 보지 못했거나 비교가 어려운 것)**"] + [f"- {n}" for n in res["comparability"]["notes"]]
    L += ["", "_알려진 취약점 DB 에 있는 것만 봅니다. **취약점이 없다는 것이 안전을 뜻하지 않습니다.** 도달 가능성(실제 악용 여부)은 판단하지 않습니다._"]
    return "\n".join(L)


# ------------------------------------------------------------------ 스캐너 실행(어댑터 경계): 외부 도구는 명시한 경로로, 셸 없이
def _db_meta(cache_dir) -> dict | None:
    try:
        m = json.loads((pathlib.Path(cache_dir) / "db" / "metadata.json").read_text(encoding="utf-8"))
        return {"version": m.get("Version"), "updated_at": m.get("UpdatedAt"), "downloaded_at": m.get("DownloadedAt")}
    except (OSError, ValueError):
        return None


def find_unscanned(root: pathlib.Path, scanned_targets: set[str], max_depth: int = 4) -> list[str]:
    """스캐너가 읽지 않은 의존성 후보 파일(이름이 잠금 파일처럼 보이는데 보고서의 Target 에 없는 것)."""
    out = []
    root = pathlib.Path(root)
    base_depth = len(root.parts)
    for p in sorted(root.rglob("*")):
        if len(p.parts) - base_depth > max_depth or any(part in _SKIP_DIRS for part in p.parts[len(root.parts):]):
            continue
        if p.is_file() and _LOCK_HINT.search(p.name):
            rel = p.relative_to(root).as_posix()
            if rel not in scanned_targets:
                out.append(rel)
    return out


def run_scan(trivy: str, target: str, out: str, kind: str = "fs", cache_dir: str | None = None, skip_db_update: bool = False,
             file_patterns: list[str] | None = None, timeout: int = 900, verification: dict | None = None) -> dict:
    """Trivy 를 실행해 JSON 보고서를 만들고 `_arg`(DB 시점, 인식하지 못한 의존성 파일)를 덧붙여 저장한다. 반환: 정규화한 보고서."""
    if kind not in ("fs", "image"):
        raise ScanError("kind 는 fs 또는 image")
    tmp = pathlib.Path(out).with_suffix(".trivy.tmp.json")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    argv = [trivy] + (["--cache-dir", cache_dir] if cache_dir else []) + [kind, "--scanners", "vuln", "--format", "json", "--output", str(tmp), "--list-all-pkgs"]
    if skip_db_update:
        argv.append("--skip-db-update")
    for pat in (DEFAULT_FILE_PATTERNS if file_patterns is None else file_patterns):
        argv += ["--file-patterns", pat]
    argv.append(target)
    try:
        p = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           env={**__import__("os").environ, "TRIVY_DISABLE_TELEMETRY": "1"})
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ScanError(f"스캐너를 실행하지 못했다: {e}") from None
    if p.returncode != 0 or not tmp.exists():
        raise ScanError(f"스캐너가 실패했다(종료 코드 {p.returncode}): {(p.stderr or '').strip()[-300:]}")
    d = json.loads(tmp.read_text(encoding="utf-8"))
    tmp.unlink(missing_ok=True)
    scanned = {r.get("Target") for r in d.get("Results") or []}
    d["_arg"] = {"db": _db_meta(cache_dir) if cache_dir else None, "scanner_verification": verification,
                 "unscanned_files": find_unscanned(pathlib.Path(target), scanned) if kind == "fs" and pathlib.Path(target).is_dir() else []}
    pathlib.Path(out).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(out).write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return load_report(d)
