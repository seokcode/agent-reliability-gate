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


# 모델이 거부하는 매개변수를 한 번 배워 (게이트웨이, 모델)별로 기억한다(#143). 다른 회사 모델은 `max_tokens` 대신 `max_completion_tokens` 를 요구하거나
# 기본값 아닌 `temperature` 를 거부하거나 `metadata`(목록 값 포함)를 받지 않을 수 있다 — 400 응답이 그 매개변수를 지적할 때만 조정한다.
_LEARNED: dict = {}
_MAX_TWEAKS = 3


def _apply_tweaks(body, learned):
    b = dict(body)
    if "max_completion_tokens" in learned and "max_tokens" in b:
        b["max_completion_tokens"] = b.pop("max_tokens")
    if "no_temperature" in learned:
        b.pop("temperature", None)
    if "no_metadata" in learned:
        b.pop("metadata", None)
    return b


def _learn_from_400(text, learned):
    """400 응답 본문이 어떤 매개변수를 지적하는지 보고 조정 이름을 돌려준다. 모르면 None.
    다른 스레드가 이미 배운 조정이어도 돌려준다 — 병렬 호출에서 옛 요청의 400 이 늦게 도착할 수 있고, 그때 한 번 다시 보내면 된다.
    무한 재시도는 호출 쪽의 횟수 상한(_MAX_TWEAKS)이 막는다."""
    t = (text or "").lower()
    hits = [name for name, needle in (("max_completion_tokens", "max_completion_tokens"), ("no_temperature", "temperature"), ("no_metadata", "metadata"))
            if needle in t]
    fresh = [h for h in hits if h not in learned]
    return (fresh or hits or [None])[0]


# 결과에 값을 남겨도 되는 생성 매개변수(#191). ARG_EXTRA_BODY 에 api_key·extra_headers·user 같은 값이 들어와도 결과·DB 에 새지 않게 허용 목록으로 거른다.
RECORDABLE_PARAMS = ("temperature", "max_tokens", "max_completion_tokens", "top_p", "top_k", "seed", "stop", "n",
                     "frequency_penalty", "presence_penalty", "reasoning_effort", "response_format")


def _recordable_params(sent: dict) -> dict:
    out = {}
    for k, v in sent.items():
        if k in ("messages", "metadata", "model"):
            continue
        if k in RECORDABLE_PARAMS:
            s = json.dumps(v, ensure_ascii=False, default=str)
            out[k] = v if len(s) <= 200 else s[:200] + "…"
        else:
            out.setdefault("_other_keys", []).append(k)       # 값은 남기지 않고 이름만(비밀값일 수 있다)
    return out


def call_llm(model, prompt, temperature=0.0, max_tokens=120, metadata=None):
    """LiteLLM 프록시 경유 호출. 반환: text, 토큰, cost_header(없으면 None), latency_ms(벽시계), litellm_call_id.
    metadata 는 LiteLLM 의 Langfuse 콜백에 전달돼 trace 이름·태그·세션에 쓰인다."""
    t0 = time.time()
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature, "max_tokens": max_tokens}
    if metadata:
        body["metadata"] = metadata
    extra = cfg("ARG_EXTRA_BODY", "")        # JSON 객체. 요청 본문에 추가로 넣을 필드(예: {"reasoning_effort": "low"}). 이미 있는 필드는 덮어쓰지 않는다
    if extra:
        try:
            extra_d = json.loads(extra)
            assert isinstance(extra_d, dict)
        except (ValueError, AssertionError):
            raise ValueError("ARG_EXTRA_BODY 는 JSON 객체여야 한다(예: {\"reasoning_effort\": \"low\"})") from None
        for k, v in extra_d.items():
            body.setdefault(k, v)
    learned = _LEARNED.setdefault((gateway_url(), model), set())
    tweaks = 0
    # Upstage 는 모델별 분당 요청 한도(예: solar-pro4 100 RPM)가 있어 429 가 날 수 있다 -> 대기 후 재시도(최대 20회, 대기 4초씩 늘려 최대 30초).
    for attempt in range(20):
        try:
            sent = _apply_tweaks(body, learned)
            tweaks_used = sorted(learned)          # 이 요청에 실제로 적용한 조정(다른 스레드가 나중에 배운 것은 섞지 않는다)
            with _req("/v1/chat/completions", sent, "POST") as r:
                j = json.load(r)
                cost = r.headers.get("x-litellm-response-cost")
                call_id = r.headers.get("x-litellm-call-id")
                # 게이트웨이가 알려 주는 실제 연결 정보(비밀값 아님). 제공사가 응답 model 필드에 별칭만 돌려줘도(2026-11-16 Upstage 실확인)
                # 게이트웨이 설정의 상위 모델 이름이 바뀌면 여기서 드러난다. api_base 는 내부 주소일 수 있어 기록하지 않는다
                gw_name = r.headers.get("x-litellm-model-name")
                gw_id = r.headers.get("x-litellm-model-id")
                gw_ver = r.headers.get("x-litellm-version")
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 19:
                time.sleep(min(4 * (attempt + 1), 30))
                t0 = time.time()  # 지연 측정에서 재시도 대기 시간을 뺀다
                continue
            if e.code == 400:
                text = e.read().decode("utf-8", "replace")
                new = _learn_from_400(text, learned) if tweaks < _MAX_TWEAKS else None
                if new:
                    learned.add(new)
                    tweaks += 1
                    t0 = time.time()
                    continue
                # 원인을 알 수 있게 응답 본문을 오류에 붙인다(키는 요청 헤더에만 있고 응답에는 없다)
                raise urllib.error.HTTPError(e.url, e.code, f"{e.reason}: {text[:300]}", e.headers, None) from None
            raise
    return {"text": j["choices"][0]["message"]["content"] or "",
            "prompt_tokens": j["usage"]["prompt_tokens"], "completion_tokens": j["usage"]["completion_tokens"],
            "cost_header": float(cost) if cost not in (None, "") else None,
            # 헤더가 없을 때만 설정 단가로 추정(#45). 측정값과 섞지 않도록 따로 둔다
            "cost_estimate": estimate_cost(model, j["usage"]["prompt_tokens"], j["usage"]["completion_tokens"]) if cost in (None, "") else None,
            "finish_reason": j["choices"][0].get("finish_reason"),
            "latency_ms": (time.time() - t0) * 1000.0, "litellm_call_id": call_id,
            # 실제로 보낸 매개변수(400 학습으로 temperature 를 빼거나 max_tokens 이름을 바꾼 뒤의 값)와 응답한 모델 식별자(#191)
            "sent_params": _recordable_params(sent),
            "applied_tweaks": tweaks_used, "response_model": j.get("model"),
            "gateway_model_name": gw_name or None, "gateway_model_id": gw_id or None, "gateway_version": gw_ver or None}


_price_cache = {}
_PRICES_FILE = pathlib.Path(__file__).with_name("prices.yaml")
_configured: dict | None = None


def configured_prices() -> dict:
    """설정된 단가표(#45, arg/prices.yaml 또는 ARG_PRICES_FILE). 게이트웨이가 비용 헤더를 주지 않을 때 추정에만 쓴다."""
    global _configured
    if _configured is None:
        import yaml
        path = pathlib.Path(cfg("ARG_PRICES_FILE") or _PRICES_FILE)
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except FileNotFoundError:
            data = {}
        models = {}
        for name, p in (data.get("models") or {}).items():
            try:
                i, o = float(p["input_per_1m"]), float(p["output_per_1m"])
            except (KeyError, TypeError, ValueError):
                continue                      # 형식이 틀린 항목은 '모름'으로 둔다(0원으로 보지 않는다)
            if i >= 0 and o >= 0:
                models[name] = {"input_per_1m": i, "output_per_1m": o}
        _configured = models
    return _configured


def estimate_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float | None:
    """설정 단가로 계산한 추정 비용(USD). 단가가 없으면 None(모름)."""
    p = configured_prices().get(model)
    if p is None:
        return None
    return (prompt_tokens * p["input_per_1m"] + completion_tokens * p["output_per_1m"]) / 1_000_000


def price_known(model: str) -> bool:
    """비용을 알 수 있나: 게이트웨이 가격 등록(측정) 또는 설정 단가(추정)."""
    return price_registered(model) or model in configured_prices()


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


def _norm_label_line(s):
    s = re.sub(r"[`'\"*]", "", (s or "").strip().lower())
    return re.sub(r"^(line\s*1\s*:|label\s*:|answer\s*:)\s*", "", s).strip()


def parse_label_ex(text, labels):
    """(라벨, 근거, 방식). 방식: first_line(지시대로 첫 줄에 답함) / last_line(계산 과정을 먼저 쓰고 마지막 줄에 답함) / unparsed.
    11/3 실제 호출: Claude Haiku 5.5 는 '한 단어로만 답하라'를 11% 만 지키고 풀이를 쓴 뒤 마지막 줄에 답했다 — 첫 줄만 읽으면 맞게 답한 것도 오답이 된다.
    그래서 마지막 줄이 라벨과 정확히 같으면 정답 판정에는 인정하고, 첫 줄 준수 여부는 `format_compliance` 지표로 따로 잰다."""
    lines = [l for l in (text or "").strip().splitlines() if l.strip()]
    first = _norm_label_line(lines[0]) if lines else ""
    label, mode = (first, "first_line") if first in labels else (None, None)
    if label is None:
        found = [l for l in labels if l in first]
        if len(set(found)) == 1:
            label, mode = found[0], "first_line"
    if label is None and len(lines) > 1:
        last = _norm_label_line(lines[-1]).rstrip(".")
        if last in labels:
            return last, "\n".join(lines[:-1]).strip(), "last_line"
    if label is None:
        label, mode = (first[:40] or ""), "unparsed"
    return label, "\n".join(lines[1:]).strip(), mode


def parse_label(text, labels):
    """1행(라벨)과 2행 이후(근거)로 나누고 라벨을 정규화한다. 마지막 줄 답도 인정한다(parse_label_ex)."""
    label, evidence, _ = parse_label_ex(text, labels)
    return label, evidence


CONTENT_FIELDS = ("id", "category", "expected_root_cause", "evidence")


DEFAULT_MAX_INPUT_CHARS = 30000
_CUT_MARK = "\n…(입력 길이 상한으로 중간 생략)…\n"


def cap_input(text, max_chars=DEFAULT_MAX_INPUT_CHARS):
    """케이스 입력(로그 등)의 길이 상한(#201). (잘린 텍스트, 잘렸는가, 원래 글자 수) 를 돌려준다.
    max_chars 가 0 이거나 길이가 이하면 그대로. 실패 원인은 보통 끝에 있으므로 앞 20% + 뒤 나머지를 남긴다.
    모델마다 컨텍스트 한도가 달라 같은 입력이 어떤 모델에서만 400 으로 거부되는 것을 막는다(모든 모델에 같은 길이를 보낸다)."""
    n = len(text or "")
    if not max_chars or n <= max_chars:
        return text, False, n
    head = int(max_chars * 0.2)
    tail = max(0, max_chars - head - len(_CUT_MARK))
    return text[:head] + _CUT_MARK + (text[-tail:] if tail else ""), True, n


def cases_digest(path):
    """케이스 파일의 '비교에 영향을 주는' 내용 필드만 해시. status·검수 메타데이터가 바뀌어도 같은 데이터셋으로 본다."""
    rows = [json.loads(l) for l in pathlib.Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    # accept(#209)는 정답의 정의이므로 지문에 넣되, 있는 케이스에서만 넣어 기존 데이터셋의 지문은 바뀌지 않는다.
    canon = json.dumps([{**{k: r[k] for k in CONTENT_FIELDS}, **({"accept": sorted(r["accept"])} if r.get("accept") else {})} for r in rows],
                       ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:16]


def accepted_labels(case):
    """정답으로 인정하는 라벨 집합(스페셜 저지, #209): expected_root_cause + 선택 필드 accept."""
    exp = (case.get("expected_root_cause") or "").strip()
    return {exp} | {str(x).strip() for x in (case.get("accept") or [])}


def trace_id_for(run_id, case_id, rep, kind="agent"):
    """결정적 32자리 16진수 trace id (OpenTelemetry/Langfuse 형식). 같은 입력이면 항상 같은 id."""
    return hashlib.sha256(f"{run_id}|{case_id}|{rep}|{kind}".encode()).hexdigest()[:32]
