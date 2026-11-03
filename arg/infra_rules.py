"""이미지(Dockerfile)·웹 서버 설정의 **결정적 규칙**(T1) — 파일 전체 텍스트를 받아 (줄 번호, 설명) 목록을 돌려준다. 모델 호출 없음, 외부 도구 없음.

근거(출처를 남겨 두는 이유: 장기적으로 ARG 자체 규칙 모음으로 발전시킬 때 되짚을 수 있게 하려는 것)
- 웹 보안 헤더: OWASP Secure Headers Project 의 응답 헤더 문서(https://secure-headers-project.owasp.org/response-headers/) 가 "Active" 로 분류한
  Strict-Transport-Security, X-Frame-Options, X-Content-Type-Options, Content-Security-Policy, Referrer-Policy, Cross-Origin-* 등과, "Deprecated" 로 분류한
  Feature-Policy, Expect-CT, Public-Key-Pins, X-XSS-Protection. (Permissions-Policy 는 문서가 working draft 로 표시한다.)
- 이미지: CIS Docker Benchmark 4장(비루트 사용자 4.1, HEALTHCHECK 4.6, update 단독 사용 금지 4.7, COPY 우선 4.9)과 Hadolint 계열 규칙의 취지를 따랐다.
  번호는 출처·판에 따라 달라 코드에 박지 않았다. 이 구현은 해당 도구의 코드를 가져오지 않았고 규칙의 취지만 직접 구현한 것이다.
한계: 파일 하나만 본다 — include·상위 컨텍스트·빌드 인자로 정해지는 값은 보지 못한다. 규칙은 제안이며 사람이 검토해야 한다."""
from __future__ import annotations

import re

# ------------------------------------------------------------------ 웹 서버 설정 (nginx add_header / Apache Header)
_NGINX = re.compile(r"^\s*add_header\s+([A-Za-z0-9\-]+)\s+(.*?);?\s*$", re.I)
_APACHE = re.compile(r"^\s*Header\s+(?:always\s+)?(?:set|add|append|merge)\s+([A-Za-z0-9\-]+)\s*(.*)$", re.I)
_TLS = re.compile(r"(?i)\blisten\b[^;#\n]*\b(?:ssl|443)\b|\bssl_certificate\b|\bSSLEngine\s+on\b|<VirtualHost[^>]*:443")

CORE_HEADERS = ["Content-Security-Policy", "X-Content-Type-Options", "Referrer-Policy"]
EXTRA_HEADERS = ["Permissions-Policy", "Cross-Origin-Opener-Policy", "Cross-Origin-Resource-Policy", "Cross-Origin-Embedder-Policy"]
DEPRECATED_HEADERS = ["Feature-Policy", "Expect-CT", "Public-Key-Pins", "X-XSS-Protection"]


def _headers(text: str) -> dict[str, tuple[int, str]]:
    """헤더 이름(소문자) -> (줄 번호, 값). 주석 줄은 건너뛴다."""
    out: dict[str, tuple[int, str]] = {}
    for no, ln in enumerate(text.splitlines(), 1):
        if ln.lstrip().startswith("#"):
            continue
        m = _NGINX.match(ln) or _APACHE.match(ln)
        if m:
            out.setdefault(m.group(1).lower(), (no, m.group(2).strip().strip('"')))
    return out


def webconf_findings(rule: str, text: str) -> list[tuple[int, str]]:
    h = _headers(text)
    if rule == "web_headers_core":
        out = [(0, f"{name} 없음") for name in CORE_HEADERS if name.lower() not in h]
        csp = h.get("content-security-policy", (0, ""))[1].lower()
        if "x-frame-options" not in h and "frame-ancestors" not in csp:           # 프레임 삽입 방어: X-Frame-Options 또는 CSP frame-ancestors
            out.append((0, "프레임 삽입 방어 없음(X-Frame-Options 또는 CSP frame-ancestors)"))
        return out
    if rule == "web_headers_hsts":
        if _TLS.search(text) and "strict-transport-security" not in h:           # HSTS 는 HTTPS 에서만 의미가 있다 — TLS 설정이 보일 때만 요구
            return [(0, "Strict-Transport-Security 없음(이 설정이 TLS 를 종단한다)")]
        return []
    if rule == "web_headers_extra":
        return [(0, f"{name} 없음") for name in EXTRA_HEADERS if name.lower() not in h]
    if rule == "web_headers_deprecated":
        return [(h[name.lower()][0], f"사용 중단된 헤더 {name}") for name in DEPRECATED_HEADERS if name.lower() in h]
    raise KeyError(rule)


def has_tls(text: str) -> bool:
    return bool(_TLS.search(text))


# ------------------------------------------------------------------ Dockerfile
_ROOT_USERS = {"root", "0", "root:root", "0:0", "root:0", "0:root"}
_NONROOT_BASE = re.compile(r"(?i)unprivileged|nonroot|rootless")


def parse_dockerfile(text: str) -> list[dict]:
    """[(줄 번호, 지시어, 인자)] 로 분해한다(줄 이음 `\\` 과 주석 처리). 단계(stage) 목록: {name, base, line, instrs}."""
    lines = text.splitlines()
    instrs: list[tuple[int, str, str]] = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s or s.startswith("#"):
            i += 1
            continue
        start, buf = i + 1, s
        while buf.endswith("\\") and i + 1 < len(lines):
            i += 1
            nxt = lines[i].strip()
            if nxt.startswith("#"):
                continue
            buf = buf[:-1].rstrip() + " " + nxt
        m = re.match(r"(\w+)\s*(.*)", buf, re.S)
        if m:
            instrs.append((start, m.group(1).upper(), m.group(2).strip()))
        i += 1
    stages: list[dict] = []
    for ln, ins, arg in instrs:
        if ins == "FROM":
            m = re.match(r"(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", arg, re.I)
            stages.append({"name": (m.group(2) if m and m.group(2) else None), "base": (m.group(1) if m else arg), "line": ln, "instrs": []})
        elif stages:
            stages[-1]["instrs"].append((ln, ins, arg))
    return stages


def _stage_names(stages):
    return {s["name"].lower() for s in stages if s["name"]}


def _effective_user(stages, idx, seen=None):
    """단계의 최종 USER (없으면 상속). 알 수 없으면 None."""
    st = stages[idx]
    users = [a.split()[0] for _, ins, a in st["instrs"] if ins == "USER" and a.split()]
    if users:
        return users[-1].lower()
    base = st["base"].lower()
    for j in range(idx):
        if stages[j]["name"] and stages[j]["name"].lower() == base:
            return _effective_user(stages, j)
    return None


def dockerfile_findings(rule: str, text: str) -> list[tuple[int, str]]:
    stages = parse_dockerfile(text)
    if not stages:
        return []
    names = _stage_names(stages)
    if rule == "image_healthcheck":
        has = any(ins == "HEALTHCHECK" and not arg.upper().startswith("NONE") for st in stages for _, ins, arg in st["instrs"])
        return [] if has else [(stages[-1]["line"], "HEALTHCHECK 가 없다(일회성 Job 이미지라면 해당 없을 수 있다)")]
    if rule == "image_nonroot_user":
        used_as_base = {s["base"].lower() for s in stages}
        for st in stages:                                              # COPY --from=<단계> 로 산출물만 가져가는 빌더 단계도 최종 이미지가 아니다
            for _, ins, arg in st["instrs"]:
                m = re.search(r"--from=(\S+)", arg) if ins in ("COPY", "ADD") else None
                if m:
                    used_as_base.add(m.group(1).lower())
        out = []
        for idx, st in enumerate(stages):
            if st["name"] and st["name"].lower() in used_as_base:      # 다른 단계의 베이스이거나 산출물 복사원이면 최종 이미지가 아니다
                continue
            user = _effective_user(stages, idx)
            if user is None:
                if not _NONROOT_BASE.search(st["base"]):
                    out.append((st["line"], f"USER 가 없어 root 로 실행된다(단계 {st['name'] or st['base']})"))
            elif user in _ROOT_USERS:
                out.append((st["line"], f"root 로 실행된다(USER {user}, 단계 {st['name'] or st['base']})"))
        return out
    if rule == "image_base_digest":
        return [(st["line"], f"베이스 이미지 {st['base']} 를 다이제스트(@sha256:)로 고정하지 않았다") for st in stages
                if st["base"].lower() not in names and st["base"].lower() != "scratch" and "@sha256:" not in st["base"] and "$" not in st["base"]]
    if rule == "image_add_instead_of_copy":
        out = []
        for st in stages:
            for ln, ins, arg in st["instrs"]:
                if ins == "ADD":
                    src = arg.replace("--chown", "").split()
                    srcs = [x for x in src if not x.startswith("--")][:-1] or [""]
                    if not any(re.match(r"(?i)https?://|git@", x) or re.search(r"(?i)\.(tar|tgz|gz|bz2|xz|zip)$", x) for x in srcs):
                        out.append((ln, "로컬 파일은 ADD 대신 COPY 를 쓴다"))
        return out
    if rule == "image_apt_update_alone":
        out = []
        for st in stages:
            for ln, ins, arg in st["instrs"]:
                if ins == "RUN" and re.search(r"apt(-get)?\s+update", arg) and not re.search(r"apt(-get)?\s+(?:-\S+\s+)*install", arg):
                    out.append((ln, "apt-get update 만 단독으로 실행(캐시된 낡은 목록 위험) — install 과 같은 RUN 으로"))
        return out
    raise KeyError(rule)
