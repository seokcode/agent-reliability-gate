"""`web-check`(수동)와 `web-probe`(능동, 크롤링 포함)가 함께 쓰는 **응답 판정 규칙**(T1 결정적, 모델 호출 없음).

여기 있는 함수는 이미 받은 응답(상태·헤더·본문)만 본다. 네트워크 요청을 보내지 않으므로 어느 도구가 받은 응답에든 같은 기준을 적용할 수 있다.
규칙은 "변경 전후로 같은 응답을 비교해 규칙으로 판정할 수 있는가"를 기준으로 골랐다(공격 페이로드·브라우저 렌더링이 필요한 판정은 넣지 않는다).

한계(공통): 정규식·문구 패턴이다. 앱이 오류를 다른 형식으로 숨기거나(소스맵·JSON 구조 등) 정상 기능이 비슷한 문구를 내면 미탐·오탐이 있다.
`*` CORS 는 일부러 공개한 API 에서도 나온다(경고일 뿐 차단하지 않는다)."""
from __future__ import annotations

import html
import re

_TAGS = re.compile(r"<[^>]+>")


def plain(body: str) -> str:
    """HTML 태그를 줄바꿈으로 바꾸고 엔티티(&nbsp; &amp; …)를 푼다. 렌더링된 스택 트레이스(`<li>&nbsp;at …</li>`)를 줄 단위로 보기 위함."""
    return html.unescape(_TAGS.sub("\n", body or ""))


# ---- A10: 오류 정보 노출 --------------------------------------------------
_JS_FRAME = re.compile(r"\bat\s+(?:[^\n()]{1,80}\s+\()?[^\s()<>]+\.(?:m?js|cjs|tsx?|jsx):\d+:\d+\)?")
TRACE_PATTERNS = [
    (re.compile(r"Traceback \(most recent call last\)"), "Python 스택 트레이스"),
    (re.compile(r"\bat [\w.$<>]+\([\w$]+\.java:\d+\)"), "Java 스택 트레이스"),
    (re.compile(r"Exception in thread|System\.[A-Za-z.]*Exception|Stack trace:", re.I), "예외·스택 트레이스 문구"),
    (re.compile(r"#\d+ [^\n]*\.php\(\d+\)"), "PHP 스택 트레이스"),
    (re.compile(r"(?:Warning|Fatal error|Notice|Parse error|Deprecated)\s*:[^\n]{0,300}?\s+in\s+\S+\.php\s+on\s+line\s+\d+", re.I), "PHP 오류 메시지(파일 경로·줄 번호)"),
    (re.compile(r"You have an error in your SQL syntax|SQLSTATE\[|sqlite3\.OperationalError|ORA-\d{5}|unterminated quoted string|SQLITE_ERROR", re.I), "SQL 오류 메시지"),
    (re.compile(r"Werkzeug Debugger|DEBUG = True|Whoops! There was an error", re.I), "디버그 화면"),
]


def error_leak(status: int, body: str) -> tuple[str, str] | None:
    """본문에 스택 트레이스·SQL 오류·디버그 화면이 있으면 (라벨, 심각도). HTML 로 렌더링된 JS 스택(`&nbsp;at /app/x.js:12:3`)도 본다(프레임 2개 이상일 때)."""
    text = body or ""
    pl = plain(text)
    for rx, label in TRACE_PATTERNS:
        if rx.search(text) or rx.search(pl):
            return label, "warn"
    if len(_JS_FRAME.findall(pl)) >= 2:
        return "JavaScript 스택 트레이스", "warn"
    if status >= 500:
        return "서버 오류(본문 노출은 없음)", "info"
    return None


# ---- A02: CORS·CSP --------------------------------------------------------
def cors_findings(headers: dict[str, list[str]]) -> list[tuple[str, str]]:
    """Access-Control-Allow-Origin 이 `*` 또는 `null` 이면 경고. 인증 쿠키와 함께 `*` 는 브라우저가 막지만 설정 오류라 더 강한 표현을 쓴다."""
    out = []
    v = (headers.get("access-control-allow-origin") or [""])[0].strip()
    creds = (headers.get("access-control-allow-credentials") or [""])[0].strip().lower() == "true"
    if v == "*":
        out.append(("CORS 가 모든 출처(*)를 허용한다" + (" (Allow-Credentials: true 와 함께)" if creds else ""), "warn"))
    elif v.lower() == "null":
        out.append(("CORS 가 Origin: null 을 허용한다(샌드박스 iframe·파일 출처에서 접근 가능)", "warn"))
    return out


UGC_HOSTS = ("pastebin.com", "hastebin.com", "raw.githubusercontent.com", "gist.githubusercontent.com")      # 사용자가 임의 내용을 올리는 서비스: script-src 에 허용하면 우회 경로가 된다


def csp_weak(csp: str) -> str | None:
    """CSP 가 있는데 script 실행 출처가 사실상 열려 있으면 설명 문자열. script-src(없으면 default-src)만 본다."""
    if not csp:
        return None
    dirs = {}
    for part in csp.split(";"):
        toks = part.strip().split()
        if toks:
            dirs.setdefault(toks[0].lower(), toks[1:])
    src = dirs.get("script-src") or dirs.get("default-src")
    if not src:
        return None
    low = [t.lower() for t in src]
    bad = [t for t in low if t in ("'unsafe-inline'", "'unsafe-eval'", "*", "data:", "http:", "https:")]
    if bad and "'strict-dynamic'" not in low:
        return f"CSP script 출처가 느슨하다: {' '.join(sorted(set(bad)))}"
    ugc = sorted({h for t in low for h in UGC_HOSTS if h in t})
    if ugc:
        return f"CSP script 출처에 누구나 코드를 올릴 수 있는 호스트가 있다: {', '.join(ugc)}(CSP 우회에 쓰인다)"
    return None


# ---- A02: 디렉터리 목록·민감 파일 -----------------------------------------
_LISTING = re.compile(r"<title>\s*(?:Index of|listing directory)|<h1>\s*Index of |Directory listing for |<title>Directory listing|Parent Directory|\[To Parent Directory\]", re.I)
_HREF = re.compile(r"""href\s*=\s*["']?([^"'\s>#]+)""", re.I)
SENSITIVE_EXT = re.compile(r"(?:\.(?:bak|old|orig|swp|sql|sqlite3?|db|kdbx|pem|key|p12|pfx|env|conf|cfg|ini|log|zip|tar|gz|tgz|7z|pyc|dist|git)|~)$", re.I)


def dir_listing(body: str) -> dict | None:
    """디렉터리 목록 화면이면 {files: [...], sensitive: [...]}. 목록의 링크(상위 이동 제외)를 파일 이름으로 본다."""
    if not _LISTING.search(body or ""):
        return None
    names = []
    for m in _HREF.finditer(body):
        ref = m.group(1)
        if ref.startswith(("?", "#", "http://", "https://", "//", "mailto:", "javascript:")):
            continue
        base = ref.rstrip("/").split("?")[0].rsplit("/", 1)[-1] + ("/" if ref.endswith("/") else "")
        if base in ("", "..", ".", "../", "./"):
            continue
        names.append(base)
    files = sorted(set(names))
    return {"files": files, "sensitive": [n for n in files if SENSITIVE_EXT.search(n.rstrip("/").split("?")[0])]}


# ---- 알려진 노출 경로(--known-paths, 허가 대상 한정) -----------------------
# (경로, 본문 서명, 설명, 비고). 서명이 맞을 때만 지적한다: SPA 처럼 모든 경로에 200 + 같은 HTML 을 주는 앱에서 오탐이 나지 않게 한다.
KNOWN_PATHS = {
    "common": [
        ("/.git/HEAD", re.compile(r"^ref:\s*refs/", re.M), "Git 저장소 메타데이터(.git)가 공개돼 있다"),
        ("/.env", re.compile(r"^[A-Z][A-Z0-9_]{2,}=.+", re.M), "환경 변수 파일(.env)이 공개돼 있다"),
        ("/phpinfo.php", re.compile(r"phpinfo\(\)|PHP Version \d", re.I), "phpinfo() 화면이 공개돼 있다"),
        ("/server-status", re.compile(r"Apache Server Status", re.I), "Apache server-status 가 공개돼 있다"),
        ("/actuator/env", re.compile(r'"propertySources"'), "Spring Actuator env 가 공개돼 있다"),
        ("/metrics", re.compile(r"^# (?:HELP|TYPE) ", re.M), "Prometheus 지표(/metrics)가 인증 없이 공개돼 있다"),
        ("/php.ini", re.compile(r"^\[PHP\]|allow_url_fopen|display_errors", re.M | re.I), "php.ini 설정 파일이 공개돼 있다"),
        ("/setup.php", re.compile(r"Database Setup|Setup Check|installer", re.I), "설치·초기화 화면(setup.php)이 공개돼 있다"),
        ("/config/config.inc.php.dist", re.compile(r"<\?php|\$_\w+\s*\[", re.I), "설정 파일 예시(.dist) 가 공개돼 있다"),
    ],
    "wordpress": [
        ("/xmlrpc.php", re.compile(r"XML-RPC server accepts POST requests only", re.I), "xmlrpc.php 가 켜져 있다(무차별 대입·핑백 증폭에 쓰임)"),
        ("/wp-json/wp/v2/users", re.compile(r'"slug"\s*:'), "REST API 가 사용자 목록(계정명)을 인증 없이 노출한다"),
        ("/?rest_route=/wp/v2/users", re.compile(r'"slug"\s*:'), "REST API(?rest_route=)가 사용자 목록(계정명)을 인증 없이 노출한다"),
        ("/readme.html", re.compile(r"WordPress", re.I), "readme.html 이 공개돼 있다(버전 단서)"),
    ],
    # 앱 전용 프로필: 해당 앱을 시험할 때만 쓴다(범용 규칙이 아니다. 보고서에서 범용/프로필 재현율을 따로 센다)
    "juice-shop": [
        ("/ftp", re.compile(r"listing directory|Index of", re.I), "/ftp 디렉터리 목록이 공개돼 있다"),
        ("/support/logs", re.compile(r"listing directory|Index of|access\.log", re.I), "접근 로그 디렉터리가 공개돼 있다"),
        ("/rest/admin/application-configuration", re.compile(r'"server"\s*:|"application"\s*:'), "애플리케이션 설정(JSON)이 인증 없이 공개돼 있다"),
        ("/ftp/%00", re.compile(r"BadRequestError|Error: Bad Request"), "잘못된 경로 입력에 오류 화면(스택 트레이스)이 노출된다"),
        ("/web3-sandbox", re.compile(r"<app-root|<title>", re.I), "개발용 web3 샌드박스가 배포돼 있다"),
    ],
}


# ---- 크롤링 보조 -----------------------------------------------------------
_STATIC = re.compile(r"\.(?:css|js|mjs|map|png|jpe?g|gif|svg|ico|woff2?|ttf|eot|mp4|webm|pdf)(?:\?.*)?$", re.I)
_UNSAFE_LINK = re.compile(r"log-?out|sign-?out|logoff|delete|remove|destroy|reset|revoke|unsubscribe|uninstall", re.I)     # 상태를 바꾸는 GET 으로 보이는 링크(세션 종료·삭제)는 따라가지 않는다
_LINK = re.compile(r"""(?:href|src|action)\s*=\s*["']?([^"'\s>]+)""", re.I)


def same_origin_links(body: str, base_path: str) -> list[str]:
    """본문의 href·src·action 중 **같은 출처(경로형)** 만 중복 없이 반환. 정적 자산·mailto·javascript·#앵커는 뺀다."""
    import urllib.parse
    out, seen = [], set()
    for m in _LINK.finditer(body or ""):
        ref = html.unescape(m.group(1))
        if ref.startswith(("#", "mailto:", "javascript:", "data:", "tel:")):
            continue
        if ref.startswith(("http://", "https://", "//")):
            continue                    # 다른 출처로 보이는 절대 주소는 따라가지 않는다(호스트 비교는 호출 쪽 안전장치와 별개로 여기서도 막는다)
        joined = urllib.parse.urljoin(base_path, ref)
        path = urllib.parse.urlsplit(joined)
        key = path.path + (f"?{path.query}" if path.query else "")
        if not key.startswith("/") or _STATIC.search(key) or _UNSAFE_LINK.search(key) or key in seen:
            continue
        seen.add(key)
        out.append(key)
    return out


def robots_paths(body: str) -> list[str]:
    """robots.txt 의 Disallow/Allow 경로(와일드카드 없는 것만)."""
    out = []
    for line in (body or "").splitlines():
        m = re.match(r"\s*(?:Disallow|Allow)\s*:\s*(/\S*)", line, re.I)
        if m and "*" not in m.group(1) and "$" not in m.group(1):
            out.append(m.group(1))
    return list(dict.fromkeys(out))


def sitemap_paths(body: str) -> list[str]:
    import urllib.parse
    out = []
    for m in re.finditer(r"<loc>\s*([^<\s]+)\s*</loc>", body or ""):
        u = urllib.parse.urlsplit(m.group(1))
        out.append(u.path or "/")
    return list(dict.fromkeys(out))
