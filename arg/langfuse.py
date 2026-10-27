"""Langfuse REST 최소 래퍼(표준 라이브러리만). trace 존재 확인, URL 생성, 사람 검토 큐 항목 추가·조회.
주의: Langfuse v4 는 /api/public/traces 가 막혀 있어(events_only) v2/observations 로 trace 를 확인한다(2026-10-14 확인)."""
import base64, json, urllib.error, urllib.parse, urllib.request

from . import common as c


def host():
    return c.cfg("ARG_TRACE_HOST", "http://localhost:3000").rstrip("/")


def _auth():
    pk = c.cfg("ARG_TRACE_PUBLIC_KEY", "pk-lf-t1-local")
    sk = c.cfg("ARG_TRACE_SECRET_KEY", "sk-lf-t1-local")
    return "Basic " + base64.b64encode(f"{pk}:{sk}".encode()).decode()


def api(path, body=None, method="GET", timeout=60):
    req = urllib.request.Request(host() + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": _auth(), "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def project_id():
    pid = c.cfg("ARG_TRACE_PROJECT_ID")
    if pid:
        return pid
    try:
        return api("/api/public/projects")["data"][0]["id"]
    except Exception:
        return None


def trace_url(trace_id):
    pid = project_id()
    return f"{host()}/project/{pid}/traces/{trace_id}" if pid else None


def observed(trace_id):
    """이 trace 의 관측(observation)이 Langfuse 에 들어왔는지. 조회 실패는 None(확인 못 함)."""
    try:
        q = urllib.parse.urlencode({"traceId": trace_id, "limit": 1})
        d = api(f"/api/public/v2/observations?{q}", timeout=30)
        return len(d.get("data", [])) > 0
    except Exception:
        return None


def queue_id(name="human-review"):
    for q in api("/api/public/annotation-queues").get("data", []):
        if q["name"] == name:
            return q["id"]
    return None


def add_to_queue(trace_id, name="human-review"):
    qid = queue_id(name)
    if not qid:
        raise RuntimeError(f"annotation queue {name!r} 없음")
    return api(f"/api/public/annotation-queues/{qid}/items", {"objectId": trace_id, "objectType": "TRACE"}, "POST")


def resolve_run(run_id, since_iso, max_pages=40, latency_out=None):
    """이 run 의 에이전트 호출(generation 이름 'agent-<케이스>-r<반복>')이 Langfuse 에서 어느 trace 인지 찾는다.
    반환: {generation_name: trace_id}. latency_out 딕셔너리를 주면 {generation_name: 지연(ms)}도 채운다(Langfuse 가 잰 호출 시간).
    Langfuse v4 의 v2/observations 를 시작 시각부터 훑는다."""
    found, cursor = {}, None
    for _ in range(max_pages):
        q = {"limit": 100, "fromStartTime": since_iso, "type": "GENERATION", "fields": "core,basic,time,metrics"}
        if cursor:
            q["cursor"] = cursor
        try:
            d = api("/api/public/v2/observations?" + urllib.parse.urlencode(q), timeout=60)
        except Exception:
            break
        for o in d.get("data", []):
            if o.get("sessionId") == run_id and (o.get("name") or "").startswith("agent-"):
                found[o["name"]] = o["traceId"]
                if latency_out is not None and o.get("latency") is not None:
                    latency_out[o["name"]] = float(o["latency"]) * 1000.0
        cursor = (d.get("meta") or {}).get("cursor")
        if not cursor or not d.get("data"):
            break
    return found


def post_score(trace_id, name, value, comment=None, score_id=None):
    """trace 에 숫자 점수 하나를 올린다. score_id 를 주면 같은 id 로 다시 올려도 중복되지 않는다(멱등)."""
    body = {"traceId": trace_id, "name": name, "value": value, "dataType": "NUMERIC"}
    if comment:
        body["comment"] = comment[:500]
    if score_id:
        body["id"] = score_id
    return api("/api/public/scores", body, "POST")
