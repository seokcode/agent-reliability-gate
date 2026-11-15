"""`arg prompt` 하위 명령: 공개 프롬프트 템플릿을 보고, 렌더하고, 권장본과 비교하고, 내가 고친 파일을 검사한다(모델 호출 없음). 설명: docs/prompts.md"""
from __future__ import annotations

import difflib
import pathlib
import sys

from . import prompts as P

EXAMPLE_LOG = "npm error code ERESOLVE\nnpm error ERESOLVE could not resolve\n##[error]Process completed with exit code 1."
GROUPS = {"judge": P.JUDGE_GROUP}


def _ids(target: str) -> tuple[str, ...]:
    if target in GROUPS:
        return GROUPS[target]
    if target in P.BUILTIN:
        return (target,)
    raise P.PromptError(f"알 수 없는 대상 {target!r} (있는 것: {', '.join(list(P.BUILTIN) + list(GROUPS))})")


def _resolve(target: str, override_path, variables):
    """대상(템플릿 id 또는 judge 묶음)과 덮어쓰기 파일을 해석한다. 반환: {template id: Resolved}."""
    ids = _ids(target)
    ov = P.read_override(override_path) if override_path else None
    if len(ids) > 1:
        parts = P.split_group(ov, ids)
    else:
        parts = {ids[0]: ov or {}}
    out = {}
    for i in ids:
        out[i] = P.resolve(i, parts[i], variables)
    if len(ids) == 1 and ov:
        r = out[ids[0]]
        if r.foreign:
            r.problems.append(f"{ids[0]} 에 없는 구획 이름: {r.foreign} (구획: {', '.join(r.template.names())})")
    return out


def cmd_list(a) -> int:
    for i in P.BUILTIN:
        t = P.load(i)
        print(f"{i}  v{t.version}  구획: " + ", ".join(f"{s.name}{'(잠금)' if s.locked else ''}" for s in t.sections))
        print(f"    {t.description}")
        print(f"    권장 지문: {P.recommended_digest(i)}")
    print(f"판정 프롬프트 묶음(judge) 권장 지문: {P.default_group_digest()}")
    return 0


def cmd_show(a) -> int:
    for i in _ids(a.target):
        p = P.TEMPLATE_DIR / P.BUILTIN[i]
        if len(_ids(a.target)) > 1:
            print(f"===== {i} ({p.name}) =====")
        sys.stdout.write(p.read_text(encoding="utf-8"))
        if not p.read_text(encoding="utf-8").endswith("\n"):
            print()
    return 0


def cmd_render(a) -> int:
    try:
        variables = P.parse_vars(a.prompt_var)
        res = _resolve(a.target, a.override, variables)
    except P.PromptError as e:
        print(f"arg prompt render: {e}", file=sys.stderr)
        return 2
    ex_log = pathlib.Path(a.example_log).read_text(encoding="utf-8") if a.example_log else EXAMPLE_LOG
    for i, r in res.items():
        if r.problems:
            print(f"[{i}] 문제가 있어 렌더하지 않는다: " + "; ".join(r.problems), file=sys.stderr)
            return 2
        if i == "judge-recheck":
            text = P.recheck_text(r, "<criteria>", ex_log, "<agent output>", True, "<reason of this judge>", False, "<reason of the other judge>")
        elif r.template.slot:
            text = P.fill_log(P.render(r), ex_log)
        else:
            text = P.render(r)
        if len(res) > 1:
            print(f"===== {i} =====")
        print(text)
        if r.changed:
            print(f"\n[바뀐 구획: {', '.join(r.changed)}] 권장 프롬프트가 아니다(지문 {r.digest}, 권장 {P.recommended_digest(i)})", file=sys.stderr)
    return 0


def cmd_diff(a) -> int:
    try:
        res = _resolve(a.target, a.file, P.parse_vars(a.prompt_var))
    except P.PromptError as e:
        print(f"arg prompt diff: {e}", file=sys.stderr)
        return 2
    n = 0
    for i, r in res.items():
        base = P.load(i)
        for s, b in zip(r.template.sections, base.sections):
            if s.body == b.body:
                continue
            n += 1
            print(f"### {i} / 구획 {s.name}  (권장 지문 {P.section_digest(b)} -> {P.section_digest(s)})")
            for ln in difflib.unified_diff(b.body.splitlines(), s.body.splitlines(), "권장", "내 파일", lineterm="", n=1):
                print(ln)
    if not n:
        print("권장 프롬프트와 같다(바뀐 구획 없음).")
    else:
        print(f"\n{n}개 구획이 권장본과 다르다. 이 프롬프트는 검증되지 않았다: 정확도·형식 성공률이 보장되지 않고 이전 결과와 비교할 수 없다.")
    return 0


def cmd_validate(a) -> int:
    try:
        res = _resolve(a.target, a.file, P.parse_vars(a.prompt_var))
    except P.PromptError as e:
        print(f"arg prompt validate: {e}", file=sys.stderr)
        return 2
    bad = False
    for i, r in res.items():
        for p in r.problems:
            print(f"[{i}] 거부: {p}")
            bad = True
        for n in r.notes:
            print(f"[{i}] 알림: {n}")
        if not r.problems:
            state = "권장본과 같다" if r.recommended else f"권장본과 다르다(바뀐 구획: {', '.join(r.changed)})"
            print(f"[{i}] 통과: {state}")
    if not bad and any(not r.recommended for r in res.values()):
        print(P.WARNING_TEXT)
    return 1 if bad else 0


def add_parser(sub) -> None:
    pr = sub.add_parser("prompt", help="공개 프롬프트 템플릿 보기·렌더·권장본과 비교·내 파일 검사(모델 호출 없음, docs/prompts.md)")
    ps = pr.add_subparsers(dest="prompt_cmd", required=True)
    t_help = "대상: classify-p1(분류), judge-evidence, judge-recheck, judge(판정 프롬프트 묶음)"
    p = ps.add_parser("list", help="내장 템플릿과 권장 지문"); p.set_defaults(fn=cmd_list)
    p = ps.add_parser("show", help="권장 템플릿 파일 그대로 출력(구획 표시 포함)"); p.add_argument("target", help=t_help); p.set_defaults(fn=cmd_show)
    p = ps.add_parser("render", help="변수를 채운 최종 프롬프트 미리보기(로그 자리는 예시 로그)")
    p.add_argument("target", help=t_help); p.add_argument("--override", help="바꿀 구획만 담은 파일(또는 전체 템플릿 파일)")
    p.add_argument("--prompt-var", action="append", default=[], metavar="이름=값"); p.add_argument("--example-log", help="로그 자리에 넣을 파일")
    p.set_defaults(fn=cmd_render)
    p = ps.add_parser("diff", help="내 파일이 권장본과 어느 구획에서 얼마나 다른지"); p.add_argument("target", help=t_help); p.add_argument("file")
    p.add_argument("--prompt-var", action="append", default=[], metavar="이름=값"); p.set_defaults(fn=cmd_diff)
    p = ps.add_parser("validate", help="내 파일 검사: 잠금 구획·로그 자리·변수·라벨 14종. 문제가 있으면 종료 코드 1")
    p.add_argument("target", help=t_help); p.add_argument("file")
    p.add_argument("--prompt-var", action="append", default=[], metavar="이름=값"); p.set_defaults(fn=cmd_validate)
