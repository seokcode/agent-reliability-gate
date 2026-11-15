"""검증된 분류 프롬프트(P1: 벤치마크 `prompts/p1_xml_v4.txt`)를 구획 표시가 있는 공개 템플릿 파일로 한 번 변환한다(개발자용, 실행 시에는 쓰지 않는다).

구획 표시(`#@@ ...`) 줄은 렌더링에서 제거되므로, 구획 본문을 이어 붙인 결과는 원본 P1 과 바이트 단위로 같다. 이 스크립트는 그것을 직접 검사한다.
사용: python scripts/gen_prompt_templates.py <p1_xml_v4.txt 경로>
"""
import hashlib
import pathlib
import sys

SRC = pathlib.Path(sys.argv[1])
OUT = pathlib.Path(__file__).resolve().parents[1] / "arg" / "prompts" / "templates" / "classify_p1.txt"
raw = SRC.read_bytes().decode("utf-8")
text = raw.replace("\r\n", "\n")
lines = text.split("\n")
# 마지막 요소는 마지막 개행 뒤의 빈 문자열이다(원본이 개행으로 끝나면).
ends_nl = text.endswith("\n")
if ends_nl:
    lines = lines[:-1]


def at(prefix, start=0):
    for i in range(start, len(lines)):
        if lines[i].startswith(prefix):
            return i
    raise SystemExit(f"앵커를 찾지 못했다: {prefix!r}")


i_sit = at("<situation>")
i_ins = at("<instructions>")
i_bnd = at("## boundaries")
i_how = at("## how to read the log")
i_out = at("## output")
i_exn = at("## examples")
i_exs = at("<examples>")
i_att = at("<attachments>")
cuts = [("goal", 0, i_sit, ""), ("situation", i_sit, i_ins, ""), ("categories", i_ins, i_bnd, ""),
        ("boundaries", i_bnd, i_how, ""), ("how_to_read", i_how, i_out, ""), ("output", i_out, i_exn, "locked"),
        ("examples_intro", i_exn, i_exs, ""), ("examples", i_exs, i_att, ""), ("log", i_att, len(lines), "locked")]
head = [
    "#@@ template classify-p1",
    "#@@ version 1",
    "#@@ slot {LOG}",
    "#@@ description 참조용 CI 실패 로그 분류 프롬프트(14라벨). 벤치마크 P1(p1_xml_v4)과 같은 내용이다. docs/prompts.md 참고.",
]
out = list(head)
for name, a, b, flag in cuts:
    out.append(f"#@@ section {name}" + (f" {flag}" if flag else ""))
    out.extend(lines[a:b])
body = "\n".join(out) + ("\n" if ends_nl else "")
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(body, encoding="utf-8", newline="\n")
# 왕복 검사: 구획 본문을 이어 붙이면 원본과 같다
rebuilt = "\n".join(l for l in out if not l.startswith("#@@ ")) + ("\n" if ends_nl else "")
assert rebuilt == text, "렌더 결과가 원본과 다르다"
print("ok", OUT, len(text), "chars; sha256[:16]=", hashlib.sha256(text.encode("utf-8")).hexdigest()[:16], "sections:", [c[0] for c in cuts])
