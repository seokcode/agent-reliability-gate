"""ARG 공용 함수: 설정(.env 의 ARG 관련 이름만 읽음), 모델 게이트웨이 호출(토큰·비용·지연·trace 메타데이터), 라벨 파싱, 케이스 지문.
표준 라이브러리만 사용한다. 설정은 모두 환경변수로 받는다(주소·경로를 코드에 박지 않음)."""
import hashlib, json, os, pathlib, re, time, urllib.error, urllib.request

REPO = pathlib.Path(__file__).resolve().parents[1]
# 새 이름(ARG_GATEWAY_*, ARG_TRACE_*)이 권장이다. 예전 이름은 deprecated 별칭으로 계속 읽는다(#81 Stage B): 새 이름이 설정돼 있으면 새 이름이 이긴다.
ENV_ALIASES = {
    "ARG_GATEWAY_URL": "LITELLM_BASE_URL",
    "ARG_GATEWAY_KEY": "LITELLM_API_KEY",
    "ARG_TRACE_HOST": "LANGFUSE_HOST",
    "ARG_TRACE_PUBLIC_KEY": "LANGFUSE_PUBLIC_KEY",
    "ARG_TRACE_SECRET_KEY": "LANGFUSE_SECRET_KEY",
    "ARG_TRACE_PROJECT_ID": "LANGFUSE_PROJECT_ID",
}
_ENV_PREFIXES = ("LITELLM_", "LANGFUSE_", "ARG_")      # 앞의 둘은 예전 이름(별칭) 호환용


def _load_env_file():
    """repo 루트 .env 에서 ARG 가 쓰는 이름(ARG_*, 예전 별칭 LITELLM_*/LANGFUSE_* 포함)만 읽는다. 다른 값(Upstage 키 등)은 읽지 않는다."""
    p = REPO / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k.startswith(_ENV_PREFIXES) and v.strip():
            os.environ.setdefault(k, v.strip().strip("\"'"))


_load_env_file()


def cfg(name, default=None):
    """환경변수를 읽는다. name 에 예전 별칭이 있으면 새 이름이 없을 때 예전 이름 값을 쓴다(빈 문자열도 '설정됨'으로 본다)."""
    if name in os.environ:
        return os.environ[name]
    legacy = ENV_ALIASES.get(name)
    if legacy and legacy in os.environ:
        return os.environ[legacy]
    return default


# 로컬 시험용 기본값(비밀 아님). 배포 환경에서는 환경변수(Secret)로 바꿔 끼운다.
def gateway_url():
    return cfg("ARG_GATEWAY_URL", "http://127.0.0.1:4000")


def gateway_key():
    return cfg("ARG_GATEWAY_KEY", "sk-local-v0-test")


def data_dir():
    d = pathlib.Path(cfg("ARG_DATA_DIR", "data/ci"))
    return d if d.is_absolute() else REPO / d


def out_dir():
    d = pathlib.Path(cfg("ARG_OUT_DIR", "out"))
    return d if d.is_absolute() else REPO / d


def _req(path, body=None, method="GET"):
    req = urllib.request.Request(gateway_url() + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + gateway_key(), "Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=180)


def call_llm(model, prompt, temperature=0.0, max_tokens=120, metadata=None):
    """LiteLLM 프록시 경유 호출. 반환: text, 토큰, cost_header(없으면 None), latency_ms(벽시계), litellm_call_id.
    metadata 는 LiteLLM 의 Langfuse 콜백에 전달돼 trace 이름·태그·세션에 쓰인다."""
    t0 = time.time()
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature, "max_tokens": max_tokens}
    if metadata:
        body["metadata"] = metadata
    # Upstage 는 모델별 분당 요청 한도(예: solar-pro4 100 RPM)가 있어 429 가 날 수 있다 -> 대기 후 재시도(최대 20회, 대기 4초씩 늘려 최대 30초).
    for attempt in range(20):
        try:
            with _req("/v1/chat/completions", body, "POST") as r:
                j = json.load(r)
                cost = r.headers.get("x-litellm-response-cost")
                call_id = r.headers.get("x-litellm-call-id")
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 19:
                time.sleep(min(4 * (attempt + 1), 30))
                t0 = time.time()  # 지연 측정에서 재시도 대기 시간을 뺀다
                continue
            raise
    return {"text": j["choices"][0]["message"]["content"] or "",
            "prompt_tokens": j["usage"]["prompt_tokens"], "completion_tokens": j["usage"]["completion_tokens"],
            "cost_header": float(cost) if cost not in (None, "") else None,
            "latency_ms": (time.time() - t0) * 1000.0, "litellm_call_id": call_id}


_price_cache = {}


def price_registered(model):
    """LiteLLM 에 이 별칭의 토큰당 가격이 등록돼 있나. 없으면 비용 0 은 '무료'가 아니라 '모름'이다."""
    if model in _price_cache:
        return _price_cache[model]
    ok = False
    try:
        with _req("/model/info") as r:
            for m in json.load(r).get("data", []):
                if m.get("model_name") == model:
                    info = m.get("model_info") or {}
                    ok = bool(info.get("input_cost_per_token")) or bool(info.get("output_cost_per_token"))
    except Exception:
        ok = False
    _price_cache[model] = ok
    return ok


def parse_label(text, labels):
    """1행(라벨)과 2행 이후(근거)로 나누고 라벨을 정규화한다."""
    lines = [l for l in (text or "").strip().splitlines() if l.strip()]
    first = lines[0].strip().lower() if lines else ""
    first = re.sub(r"[`'\"*]", "", first)
    first = re.sub(r"^(line\s*1\s*:|label\s*:)\s*", "", first).strip()
    label = first if first in labels else None
    if label is None:
        found = [l for l in labels if l in first]
        label = found[0] if len(set(found)) == 1 else (first[:40] or "")
    evidence = "\n".join(lines[1:]).strip()
    return label, evidence


CONTENT_FIELDS = ("id", "category", "expected_root_cause", "evidence")


def cases_digest(path):
    """케이스 파일의 '비교에 영향을 주는' 내용 필드만 해시. status·검수 메타데이터가 바뀌어도 같은 데이터셋으로 본다."""
    rows = [json.loads(l) for l in pathlib.Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    canon = json.dumps([{k: r[k] for k in CONTENT_FIELDS} for r in rows], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]


def trace_id_for(run_id, case_id, rep, kind="agent"):
    """결정적 32자리 16진수 trace id (OpenTelemetry/Langfuse 형식). 같은 입력이면 항상 같은 id."""
    return hashlib.sha256(f"{run_id}|{case_id}|{rep}|{kind}".encode()).hexdigest()[:32]
