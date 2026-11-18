"""`arg calls ...`(기록 읽기: summary · sample · changes)와 `arg server`(서버 한 줄 실행). 모델 호출은 없다."""
from __future__ import annotations

import json
import os
import pathlib
import sys

from . import calls as _calls
from .sink import Sink


def _sink(a) -> Sink:
    return Sink(a.dir) if getattr(a, "dir", None) else Sink()


def cmd_summary(a) -> int:
    recs = _sink(a).read()
    s = _calls.summarize(recs)
    if a.json:
        print(json.dumps(s, ensure_ascii=False, indent=2))
        return 0
    print(f"호출 {s['calls']}건, 오류 {s['errors']}건" + (f"({s['error_rate']:.1%})" if s["error_rate"] is not None else ""))
    if s["latency_p50_ms"] is not None:
        print(f"지연 p50 {s['latency_p50_ms']:.0f}ms, p90 {s['latency_p90_ms']:.0f}ms, 토큰 {s['tokens']}")
    print("비용: " + (f"{s['cost']:.4f} USD ({s['cost_known_calls']}건 기준)" if s["cost"] is not None else "모름(가격 등록 없음)"))
    for k, v in s["by_prompt"].items():
        print(f"  프롬프트 {k}: {v}건")
    for k, v in s["by_model"].items():
        print(f"  모델 {k}: {v}건")
    return 0


def cmd_changes(a) -> int:
    ch = _calls.changes(_sink(a).read())
    if a.json:
        print(json.dumps(ch, ensure_ascii=False, indent=2))
        return 0
    if not (ch["prompt_changes"] or ch["model_changes"]):
        print("변경 없음(기록 범위 안에서 프롬프트 지문·응답 모델 식별자가 그대로다)")
    for c in ch["prompt_changes"]:
        print(f"[프롬프트 변경] {c['at']} {c['prompt']}: {c['from']} -> {c['to']} (v{c['version']})")
    for c in ch["model_changes"]:
        print(f"[모델 식별자 변경] {c['at']} {c['model']}: {c['from']} -> {c['to']}")
    return 0


def cmd_sample(a) -> int:
    cases = _calls.sample_cases(_sink(a).read(), a.n, a.seed, a.prompt)
    if not cases:
        print("표본으로 만들 기록이 없다(입력 본문 저장이 꺼져 있거나 성공 호출이 없다)", file=sys.stderr)
        return 1
    _calls.write_cases(cases, a.out)
    print(f"케이스 {len(cases)}건을 썼다: {a.out}. 라벨이 없으므로 기준 답 방식(arg refs)이나 사용자 라벨이 필요하다")
    return 0


def cmd_server(a) -> int:
    """서버를 한 줄로 띄운다. DB 가 없으면 SQLite 파일을 만들고 스키마를 맞춘다(마이그레이션과 같은 모델에서 만들고 head 로 표시)."""
    if not os.environ.get("ARG_DATABASE_URL"):
        path = pathlib.Path(a.db).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        os.environ["ARG_DATABASE_URL"] = f"sqlite:///{path.as_posix()}"
        print(f"ARG_DATABASE_URL 이 없어 SQLite 를 쓴다: {path}")
    url = os.environ["ARG_DATABASE_URL"]
    if url.startswith("sqlite"):
        from ..db import admin
        from ..db.models import Base
        from ..db.session import make_engine
        eng = make_engine(url)
        try:
            fresh = not (admin.table_drift(eng).actual - {"alembic_version"})
            if fresh:
                Base.metadata.create_all(eng)
                from alembic import command
                command.stamp(admin.alembic_config(url), "head")
        finally:
            eng.dispose()
    else:
        from ..db import admin
        res = admin.upgrade(url=url)
        if not res.ok:
            print(f"arg server: 마이그레이션 실패: {res.error}", file=sys.stderr)
            return 1
    if a.dry_run:
        print(f"준비 완료(실행하지 않음): http://{a.host}:{a.port}")
        return 0
    import uvicorn
    uvicorn.run("arg.api.app:create_app", factory=True, host=a.host, port=a.port, log_level="info")
    return 0


def add_parser(sub) -> None:
    c = sub.add_parser("calls", help="SDK 가 기록한 호출 읽기: 요약·변경 감지·표본 케이스(모델 호출 없음)")
    cs = c.add_subparsers(dest="calls_cmd", required=True)
    for name, fn, help_ in (("summary", cmd_summary, "호출 수·오류·지연·토큰·비용"), ("changes", cmd_changes, "프롬프트 지문·응답 모델 식별자 변경 감지")):
        p = cs.add_parser(name, help=help_)
        p.add_argument("--dir", help="기록 폴더(기본 ARG_SDK_RECORD_DIR 또는 ./.arg/records)")
        p.add_argument("--json", action="store_true")
        p.set_defaults(fn=fn)
    p = cs.add_parser("sample", help="기록에서 표본을 골라 케이스 파일로(라벨 없음)")
    p.add_argument("--dir"); p.add_argument("--n", type=int, default=50); p.add_argument("--seed", type=int, default=0)
    p.add_argument("--prompt", help="이 이름의 프롬프트 호출만"); p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_sample)
    s = sub.add_parser("server", help="API 서버를 한 줄로 실행(DB 가 없으면 SQLite 를 만든다)")
    s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=8000)
    s.add_argument("--db", default=".arg/arg.db", help="ARG_DATABASE_URL 이 없을 때 만들 SQLite 파일")
    s.add_argument("--dry-run", action="store_true", help="DB 만 준비하고 서버는 띄우지 않는다")
    s.set_defaults(fn=cmd_server)
