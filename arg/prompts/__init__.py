"""공개 프롬프트 템플릿: ARG 가 모델에 보내는 프롬프트를 구획이 있는 텍스트 파일로 공개하고, 사용자가 구획 단위로 바꿀 수 있게 한다.

원칙
- **기본 렌더 결과는 검증된 프롬프트와 바이트 단위로 같다.** 그래서 기존 검증 결과·프롬프트 지문이 그대로 유효하다(테스트로 보장).
- 구획은 **수정 가능**(역할·지시, 라벨 정의, 경계·판단 순서, 예시)과 **잠금**(출력 형식, 로그 자리)으로 나뉜다. 잠금은 결과 파서가 의존하는
  형식과, 로그가 지시가 아니라 데이터로만 들어가야 하는 자리(프롬프트 인젝션 방어)다. 수정하려 하면 `validate` 가 거부한다.
- 바꿔도 막지는 않는다. 다만 권장본과 지문이 다르면 실행 시작에 안내하고, 결과에 기록하고, 판정 프롬프트가 다른 두 결과는 비교 불가로 본다.
- 라벨 목록(14종) 자체는 이번 범위에서 열지 않는다.
- 표준 라이브러리만 쓴다.

템플릿 파일 형식(`arg/prompts/templates/*.txt`)
  #@@ template <id>      #@@ version <n>      #@@ slot {LOG}      #@@ trim_end      #@@ description <설명>
  #@@ section <이름> [locked] [nonl] [sp]
  구획 본문... (`nonl`: 끝 개행 1개 제거, `sp`: 끝 개행 1개를 공백 1개로 바꿈)
`#@@ ` 로 시작하는 줄은 렌더링에서 제거된다. `{{이름}}` 은 변수 자리다(시스템 자리는 호출부가, 나머지는 `--prompt-var 이름=값` 으로 채운다).
"""
from __future__ import annotations

import hashlib
import pathlib
import re
from dataclasses import dataclass, field

TEMPLATE_DIR = pathlib.Path(__file__).resolve().parent / "templates"
MARK = "#@@ "
_VAR_RX = re.compile(r"\{\{\s*(\w+)\s*\}\}")

# 템플릿 id -> 파일 이름
BUILTIN = {"classify-p1": "classify_p1.txt", "judge-evidence": "judge_evidence.txt", "judge-recheck": "judge_recheck.txt"}
# 시스템이 채우는 자리(템플릿마다). 사용자 변수는 이 이름을 쓸 수 없고, 수정 가능 구획에서 시스템 자리를 쓰면 거부한다.
SYSTEM_SLOTS = {
    "classify-p1": set(),
    "judge-evidence": set(),
    "judge-recheck": {"criteria", "log", "output", "own_verdict", "own_reason", "other_verdict", "other_reason"},
}
# 판정 프롬프트 묶음: --judge-prompt 파일 하나가 이 둘의 구획을 모두 담을 수 있다(구획 이름이 겹치지 않는다)
JUDGE_GROUP = ("judge-evidence", "judge-recheck")
WARNING_TEXT = ("[프롬프트 안내] 권장 프롬프트가 아닙니다. 정확도·형식 성공률이 보장되지 않고 이전 결과와 비교할 수 없습니다")


class PromptError(ValueError):
    """프롬프트 템플릿·덮어쓰기 파일이 잘못됐다(형식·잠금·자리·변수)."""


@dataclass
class Section:
    name: str
    body: str                      # 파일에 적힌 그대로(구획 표시 줄 제외, 개행 포함)
    locked: bool = False
    nonl: bool = False
    sp: bool = False

    def rendered(self) -> str:
        b = self.body
        if self.sp:
            return (b[:-1] if b.endswith("\n") else b) + " "
        if self.nonl and b.endswith("\n"):
            return b[:-1]
        return b


@dataclass
class Template:
    id: str
    version: int
    slot: str | None
    trim_end: bool
    description: str
    sections: list[Section] = field(default_factory=list)

    def names(self) -> list[str]:
        return [s.name for s in self.sections]

    def get(self, name: str) -> Section:
        for s in self.sections:
            if s.name == name:
                return s
        raise KeyError(name)

    def text(self) -> str:
        """변수·자리를 채우기 전의 렌더 텍스트(구획 본문을 순서대로 이은 것)."""
        t = "".join(s.rendered() for s in self.sections)
        return t[:-1] if self.trim_end and t.endswith("\n") else t


def prompt_digest(text: str) -> str:
    """프롬프트 내용 해시(sha256 앞 16자). `arg.runner.prompt_digest` 와 같은 방식(CRLF/LF 표기 차이는 같은 내용으로 본다)."""
    norm = text.replace("\r\n", "\n")
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def section_digest(sec: Section) -> str:
    return prompt_digest(sec.rendered())


def _parse_marker(line: str) -> tuple[str, list[str]]:
    parts = line[len(MARK):].strip().split()
    return (parts[0] if parts else ""), parts[1:]


def parse(text: str, source: str = "<text>") -> Template:
    """템플릿 텍스트를 읽는다. 머리 표시(template/version/slot/trim_end/description) 다음에 구획이 이어진다."""
    meta: dict = {"template": None, "version": 1, "slot": None, "trim_end": False, "description": ""}
    sections: list[Section] = []
    cur: Section | None = None
    for ln in text.replace("\r\n", "\n").split("\n")[: -1 if text.endswith("\n") else None]:
        if ln.startswith(MARK):
            kind, rest = _parse_marker(ln)
            if kind == "section":
                if not rest:
                    raise PromptError(f"{source}: '#@@ section' 에 이름이 없다")
                flags = set(rest[1:])
                bad = flags - {"locked", "nonl", "sp"}
                if bad:
                    raise PromptError(f"{source}: 알 수 없는 구획 옵션 {sorted(bad)}")
                if rest[0] in [s.name for s in sections]:
                    raise PromptError(f"{source}: 구획 이름이 겹친다: {rest[0]}")
                cur = Section(rest[0], "", "locked" in flags, "nonl" in flags or "sp" in flags, "sp" in flags)
                sections.append(cur)
            elif kind == "template":
                meta["template"] = rest[0] if rest else None
            elif kind == "version":
                meta["version"] = int(rest[0]) if rest else 1
            elif kind == "slot":
                meta["slot"] = rest[0] if rest else None
            elif kind == "trim_end":
                meta["trim_end"] = True
            elif kind == "description":
                meta["description"] = " ".join(rest)
            else:
                raise PromptError(f"{source}: 알 수 없는 표시 '#@@ {kind}'")
            continue
        if cur is None:
            if ln.strip():
                raise PromptError(f"{source}: 구획 표시(#@@ section ...) 앞에 내용이 있다")
            continue
        cur.body += ln + "\n"
    if text and not text.endswith("\n") and cur is not None and cur.body.endswith("\n"):
        cur.body = cur.body[:-1]
    if not meta["template"]:
        raise PromptError(f"{source}: '#@@ template <id>' 가 없다")
    return Template(meta["template"], meta["version"], meta["slot"], meta["trim_end"], meta["description"], sections)


_CACHE: dict[str, Template] = {}


def load(template_id: str) -> Template:
    """내장 권장 템플릿을 읽는다(호출마다 새 사본이 아니라 읽기 전용으로 쓴다)."""
    if template_id not in BUILTIN:
        raise PromptError(f"알 수 없는 프롬프트 템플릿 {template_id!r} (있는 것: {', '.join(BUILTIN)})")
    if template_id not in _CACHE:
        p = TEMPLATE_DIR / BUILTIN[template_id]
        _CACHE[template_id] = parse(p.read_text(encoding="utf-8"), str(p))
    return _CACHE[template_id]


def parse_override(text: str, source: str = "<override>") -> dict[str, Section]:
    """덮어쓰기 파일: `#@@ section 이름` 구획만 담는다(바꿀 구획만 적어도 되고, 전체 템플릿 파일을 그대로 줘도 된다)."""
    out: dict[str, Section] = {}
    cur: Section | None = None
    lines = text.replace("\r\n", "\n").split("\n")
    if text.endswith("\n"):
        lines = lines[:-1]
    for ln in lines:
        if ln.startswith(MARK):
            kind, rest = _parse_marker(ln)
            if kind == "section":
                if not rest:
                    raise PromptError(f"{source}: '#@@ section' 에 이름이 없다")
                if rest[0] in out:
                    raise PromptError(f"{source}: 구획 이름이 겹친다: {rest[0]}")
                flags = set(rest[1:])
                cur = Section(rest[0], "", "locked" in flags, "nonl" in flags or "sp" in flags, "sp" in flags)
                out[rest[0]] = cur
            elif kind in ("template", "version", "slot", "trim_end", "description"):
                continue   # 전체 템플릿 파일을 그대로 줘도 된다
            else:
                raise PromptError(f"{source}: 알 수 없는 표시 '#@@ {kind}'")
            continue
        if cur is None:
            if ln.strip():
                raise PromptError(f"{source}: 구획 표시(#@@ section 이름) 앞에 내용이 있다")
            continue
        cur.body += ln + "\n"
    return out


@dataclass
class Resolved:
    """권장 템플릿에 덮어쓰기를 적용한 결과."""
    template: Template
    text: str                         # 변수·자리 채우기 전 렌더 텍스트
    digest: str
    section_digests: dict[str, str]
    changed: list[str]                # 권장본과 내용이 다른 구획 이름
    recommended: bool
    variables: dict[str, str]
    problems: list[str] = field(default_factory=list)   # validate 가 거부할 문제(있어도 resolve 는 돌려준다)
    notes: list[str] = field(default_factory=list)
    foreign: list[str] = field(default_factory=list)    # 이 템플릿에 없는 구획 이름(덮어쓰기 파일에 있었다)


def _adopt(base: Template, override: dict[str, Section] | None) -> tuple[Template, list[str], list[str]]:
    """override 의 구획을 base 사본에 적용한다. 반환: (새 템플릿, 문제 목록, 이 템플릿에 속하지 않는 구획 이름들)."""
    probs: list[str] = []
    foreign: list[str] = []
    secs = [Section(s.name, s.body, s.locked, s.nonl, s.sp) for s in base.sections]
    by = {s.name: s for s in secs}
    for name, o in (override or {}).items():
        if name not in by:
            foreign.append(name)
            continue
        tgt = by[name]
        if tgt.locked:
            if o.body != tgt.body:
                probs.append(f"구획 '{name}' 은 잠금 구획이라 바꿀 수 없다(출력 형식·로그 자리는 결과 파서와 프롬프트 인젝션 방어가 의존한다)")
            continue
        tgt.body = o.body
        # 구획 옵션(nonl/sp)은 권장 템플릿의 것을 유지한다(덮어쓰기 파일의 옵션은 무시)
    return Template(base.id, base.version, base.slot, base.trim_end, base.description, secs), probs, foreign


def _var_problems(tpl: Template, variables: dict[str, str]) -> tuple[list[str], list[str]]:
    """수정 가능 구획의 `{{이름}}` 검사. 시스템 자리는 잠금 구획에서만, 나머지는 사용자 변수로 채워야 한다."""
    system = SYSTEM_SLOTS.get(tpl.id, set())
    probs, needs = [], []
    for s in tpl.sections:
        for m in _VAR_RX.finditer(s.body):
            name = m.group(1)
            if name in system:
                if not s.locked:
                    probs.append(f"구획 '{s.name}' 은 수정 가능 구획인데 시스템 자리 {{{{{name}}}}} 를 쓰고 있다(로그·출력 같은 자리는 잠금 구획에서만 쓴다)")
            elif name not in variables:
                needs.append(name)
    return probs, sorted(set(needs))


def check_template(tpl: Template, base: Template, variables: dict[str, str] | None = None) -> tuple[list[str], list[str]]:
    """구조 검사. 반환: (문제=거부 사유, 알림=사용자가 채워야 할 변수 등)."""
    probs: list[str] = []
    notes: list[str] = []
    variables = variables or {}
    if tpl.slot:
        n_all = tpl.text().count(tpl.slot)
        in_locked = sum(s.rendered().count(tpl.slot) for s in tpl.sections if s.locked)
        if n_all != 1 or in_locked != 1:
            probs.append(f"로그 자리 {tpl.slot} 는 잠금 구획에 정확히 한 번 있어야 한다(전체 {n_all}번, 잠금 구획 안 {in_locked}번)")
        if "{evidence}" in tpl.text():
            probs.append("`{evidence}` 자리는 쓸 수 없다(로그 자리는 하나뿐이다)")
    vp, needs = _var_problems(tpl, variables)
    probs += vp
    if needs:
        notes.append("사용자 변수가 필요하다: " + ", ".join(needs) + " (--prompt-var 이름=값)")
    for s in tpl.sections:
        if MARK.strip() in s.body.replace("\n", " ").split(" ") or any(l.startswith(MARK) for l in s.body.split("\n")):
            probs.append(f"구획 '{s.name}' 본문에 구획 표시(#@@)가 들어 있다")
    probs += _domain_checks(tpl)
    return probs, notes


def _domain_checks(tpl: Template) -> list[str]:
    """템플릿별 내용 검사(라벨 14종이 그대로인가 등)."""
    probs: list[str] = []
    if tpl.id == "classify-p1":
        from ..labels import ALL as LABELS   # #202: 라벨 이름의 단일 출처(arg/labels.py)
        cat = tpl.get("categories").body
        names = re.findall(r"^- ([a-z_]+):", cat, flags=re.M)
        if sorted(names) != sorted(LABELS):
            missing, extra = sorted(set(LABELS) - set(names)), sorted(set(names) - set(LABELS))
            probs.append(f"라벨 목록(14종)은 바꿀 수 없다: 빠진 라벨 {missing}, 모르는 라벨 {extra}")
        ex = tpl.get("examples").body
        bad = sorted({m for m in re.findall(r'"label":\s*"([^"]+)"', ex) if m not in LABELS})
        if bad:
            probs.append(f"예시에 모르는 라벨이 있다: {bad}")
        if not tpl.get("output").locked:
            probs.append("output 구획이 잠금이 아니다")
    if tpl.id == "judge-evidence" and not tpl.get("criteria").body.strip():
        probs.append("criteria 구획이 비어 있다")
    return probs


def resolve(template_id: str, override: dict[str, Section] | None = None, variables: dict[str, str] | None = None) -> Resolved:
    base = load(template_id)
    tpl, probs, foreign = _adopt(base, override)
    variables = dict(variables or {})
    sys_names = SYSTEM_SLOTS.get(template_id, set())
    reserved = sorted(set(variables) & sys_names)
    if reserved:
        probs.append(f"사용자 변수 이름이 시스템 자리와 같다: {reserved}")
    cp, notes = check_template(tpl, base, variables)
    probs += cp
    changed = [s.name for s, b in zip(tpl.sections, base.sections) if s.body != b.body]
    text = tpl.text()
    r = Resolved(tpl, text, prompt_digest(text), {s.name: section_digest(s) for s in tpl.sections}, changed,
                 prompt_digest(text) == prompt_digest(base.text()), variables, probs, notes, foreign)
    return r


def recommended_digest(template_id: str) -> str:
    return prompt_digest(load(template_id).text())


def _sub(text: str, mapping: dict[str, str]) -> str:
    """`{{이름}}` 을 **한 번만** 치환한다(치환된 값 안의 `{{...}}` 는 다시 읽지 않는다 — 로그·출력 안의 문자열이 템플릿으로 해석되지 않게)."""
    def rep(m):
        k = m.group(1)
        if k not in mapping:
            raise PromptError(f"채워지지 않은 변수 {{{{{k}}}}} (--prompt-var {k}=값)")
        return mapping[k]
    return _VAR_RX.sub(rep, text)


def render(res: Resolved, system: dict[str, str] | None = None) -> str:
    """변수와 시스템 자리를 채운 최종 프롬프트. 분류 템플릿의 로그 자리(`{LOG}`)는 채우지 않는다(`fill_log` 로 채운다)."""
    if res.problems:
        raise PromptError("프롬프트에 문제가 있다: " + "; ".join(res.problems))
    mapping = {**res.variables, **(system or {})}
    return _sub(res.text, mapping)


def fill_log(text: str, evidence: str) -> str:
    """분류 프롬프트에 케이스 로그를 넣는다. 예전 프롬프트의 `{evidence}` 와 템플릿의 `{LOG}` 를 모두 지원한다(값 안의 자리표시는 다시 치환하지 않는다)."""
    if "{evidence}" in text:
        return text.replace("{evidence}", evidence)
    return text.replace("{LOG}", evidence)


def split_group(override: dict[str, Section] | None, ids=JUDGE_GROUP) -> dict[str, dict[str, Section]]:
    """한 파일의 구획을 템플릿별로 나눈다. 어느 템플릿에도 없는 구획 이름은 PromptError."""
    out = {i: {} for i in ids}
    unknown = []
    for name, sec in (override or {}).items():
        homes = [i for i in ids if name in load(i).names()]
        if not homes:
            unknown.append(name)
        for h in homes:
            out[h][name] = sec
    if unknown:
        known = sorted({n for i in ids for n in load(i).names()})
        raise PromptError(f"알 수 없는 구획 이름: {unknown} (판정 프롬프트 구획: {', '.join(known)})")
    return out


def recheck_text(res: Resolved, criteria: str, log: str, output: str, own_ok, own_reason, other_ok, other_reason, reason_max: int = 400) -> str:
    """갈림 재검토 질문(판정 템플릿 `judge-recheck`)을 채운다. 사용자가 바꿀 수 있는 구획(intro·guidance)만 템플릿에서 오고, 로그·출력·판정 자리는 잠금이다."""
    own_r = (own_reason or "(no reason recorded)")[:reason_max]
    oth_r = (other_reason or "(no reason recorded)")[:reason_max]
    return render(res, {"criteria": criteria, "log": log, "output": output,
                        "own_verdict": "YES" if own_ok else "NO", "own_reason": own_r,
                        "other_verdict": "YES" if other_ok else "NO", "other_reason": oth_r})


def info(res: Resolved) -> dict:
    """결과 JSON 에 남기는 요약."""
    return {"template": res.template.id, "version": res.template.version, "digest": res.digest,
            "sections": dict(res.section_digests), "recommended": bool(res.recommended), "changed_sections": list(res.changed)}


# ---------------------------------------------------------------- 실행 연결(run / compare 가 쓴다)
def parse_vars(pairs) -> dict[str, str]:
    """`--prompt-var 이름=값` 목록을 사전으로 읽는다(이름은 영숫자·_)."""
    out: dict[str, str] = {}
    for p in pairs or []:
        if "=" not in p:
            raise PromptError(f"--prompt-var 는 이름=값 형식이어야 한다: {p!r}")
        k, v = p.split("=", 1)
        k = k.strip()
        if not re.fullmatch(r"\w+", k):
            raise PromptError(f"--prompt-var 이름은 영숫자·_ 여야 한다: {k!r}")
        out[k] = v
    return out


def read_override(path) -> dict[str, Section]:
    p = pathlib.Path(path)
    if not p.exists():
        raise PromptError(f"덮어쓰기 파일이 없다: {p}")
    return parse_override(p.read_text(encoding="utf-8-sig"), str(p))


def group_digest(resolved: list[Resolved]) -> str:
    return prompt_digest("\n=====\n".join(r.text for r in resolved))


def default_group_digest() -> str:
    """권장 판정 프롬프트(criteria + 재검토 질문) 묶음의 지문. 예전 결과(지문 기록 없음)는 권장본으로 돌렸다고 본다."""
    return group_digest([resolve(i) for i in JUDGE_GROUP])


@dataclass
class JudgeSet:
    evidence: Resolved
    recheck: Resolved

    @property
    def digest(self) -> str:
        return group_digest([self.evidence, self.recheck])

    @property
    def recommended(self) -> bool:
        return self.evidence.recommended and self.recheck.recommended

    @property
    def changed(self) -> list[str]:
        return self.evidence.changed + self.recheck.changed

    @property
    def problems(self) -> list[str]:
        return self.evidence.problems + self.recheck.problems

    def info(self) -> dict:
        return {"digest": self.digest, "recommended": self.recommended, "changed_sections": self.changed,
                "sections": {**self.evidence.section_digests, **self.recheck.section_digests}}


def resolve_judge(override: dict[str, Section] | None = None, variables: dict[str, str] | None = None) -> JudgeSet:
    parts = split_group(override)
    return JudgeSet(resolve("judge-evidence", parts["judge-evidence"], variables), resolve("judge-recheck", parts["judge-recheck"], variables))


def resolve_agent(name: str, prompts_dir, override: dict[str, Section] | None, variables: dict[str, str] | None):
    """`arg run --prompt NAME` 해석. 반환: (프롬프트 텍스트(로그 자리 채우기 전), Resolved 또는 None).
    프롬프트 디렉터리에 `NAME.txt` 파일이 있으면 그 파일(예전 방식, 템플릿 정보 없음), 없고 NAME 이 내장 템플릿 id 면 템플릿."""
    from .. import common as _ac
    d = pathlib.Path(prompts_dir) if prompts_dir else _ac.data_dir() / "prompts"
    f = d / f"{name}.txt"
    if f.exists():
        if override:
            raise PromptError("--prompt-override 는 내장 템플릿(예: --prompt classify-p1)에만 쓸 수 있다. 직접 만든 프롬프트 파일은 파일을 고쳐 쓴다")
        return f.read_text(encoding="utf-8"), None
    if name in BUILTIN and name.startswith("classify"):
        res = resolve(name, override, variables)
        if res.problems:
            raise PromptError("프롬프트에 문제가 있다: " + "; ".join(res.problems))
        if res.foreign:
            raise PromptError(f"{name} 에 없는 구획 이름: {res.foreign} (구획: {', '.join(res.template.names())})")
        return render(res), res
    raise FileNotFoundError(f"프롬프트 {name!r} 를 찾을 수 없다: {f} 도 없고 내장 템플릿 id 도 아니다(내장: classify-p1)")


def notice_text(changed_agent: list[str] | None, changed_judge: list[str] | None) -> str | None:
    """권장 프롬프트가 아닐 때 실행 시작에 한 번 출력하는 안내."""
    parts = []
    if changed_agent:
        parts.append("분류 프롬프트 구획 " + ", ".join(changed_agent))
    if changed_judge:
        parts.append("판정 프롬프트 구획 " + ", ".join(changed_judge))
    if not parts:
        return None
    return f"{WARNING_TEXT} (바뀐 곳: {'; '.join(parts)})"
