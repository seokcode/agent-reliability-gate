"""고정된 의존성(Python requirements.lock + npm package-lock.json)의 라이선스 인벤토리를 만든다(#6). 네트워크를 쓰지 않는다.

  python scripts/license_inventory.py            # docs/license-inventory.md 를 다시 쓴다
  python scripts/license_inventory.py --check    # 파일이 최신이 아니면 실패(CI/리뷰용), 쓰지 않는다

읽는 곳: Python 은 **설치된 패키지의 메타데이터**(importlib.metadata: License-Expression → Classifier → License 필드 순), npm 은 package-lock 의
`license` 필드. 설치되지 않은 Python 핀이나 라이선스 필드가 없는 npm 항목은 숨기지 않고 `불명` 으로 표에 올린다.
분류는 **기계적 1차 분류**이며 법률 판단이 아니다(예: 'GPL with exception' 같은 복합 표현은 보수적으로 상위 위험군으로 분류).
이 도구는 LICENSE 를 고르지 않는다. 결과의 검토와 최종 결정은 사람(소유권·법무)이 한다.
"""
from __future__ import annotations

import argparse
import importlib.metadata as md
import json
import pathlib
import re
import sys
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "license-inventory.md"

CATS = ["허용형", "약한 copyleft", "강한 copyleft·비상업", "불명"]
STRONG = re.compile(r"(?<!L)GPL|AGPL|SSPL|\bCC[- ]BY[- ]NC|non-?commercial|Commons Clause|BUSL|Business Source", re.I)
WEAK = re.compile(r"LGPL|Lesser General Public|\bMPL\b|Mozilla Public|\bEPL\b|Eclipse Public|\bCDDL\b|\bOSL\b|CeCILL", re.I)
PERMISSIVE = re.compile(r"\bMIT\b|MIT-0|\bBSD|\bISC\b|Apache|\bPSF\b|Python Software Foundation|Python-2\.0|\b0BSD\b|Unlicense|\bCC0|\bCC-BY-\d|Zlib|BlueOak|\bPublic Domain\b|WTFPL|\bHPND\b|Artistic", re.I)


def classify(expr: str) -> str:
    """SPDX 식·분류자 문자열을 4개 범주로. 'A OR B' 는 가장 허용적인 쪽을 고를 수 있으나(선택권) 이 도구는 보수적으로 가장 위험한 쪽을 따른다."""
    if not expr or expr.upper() in ("UNKNOWN", "NONE"):
        return "불명"
    if STRONG.search(expr):
        return "강한 copyleft·비상업"
    if WEAK.search(expr):
        return "약한 copyleft"
    if PERMISSIVE.search(expr):
        return "허용형"
    return "불명"


def py_license(dist: md.Distribution) -> str:
    meta = dist.metadata
    expr = (meta.get("License-Expression") or "").strip()
    if expr:
        return expr
    classes = [c.split("::")[-1].strip() for c in (meta.get_all("Classifier") or []) if c.startswith("License ::") and "OSI Approved" in c or c.startswith("License :: ")]
    classes = [c for c in classes if c and c != "OSI Approved"]
    if classes:
        return " / ".join(dict.fromkeys(classes))
    lic = (meta.get("License") or "").strip().splitlines()
    return lic[0][:80] if lic else "UNKNOWN"


def python_rows(lock: pathlib.Path) -> list[dict]:
    rows = []
    for line in lock.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "==" not in line:
            continue
        name, ver = [x.strip() for x in line.split("==", 1)]
        name = name.split("[")[0]
        try:
            dist = md.distribution(name)
            lic = py_license(dist)
            installed = dist.version
        except md.PackageNotFoundError:
            lic, installed = "UNKNOWN (설치되지 않아 메타데이터를 읽지 못함)", None
        rows.append({"eco": "python", "name": name, "version": ver, "installed": installed, "license": lic, "category": classify(lic), "dev": False})
    return rows


def npm_rows(lock: pathlib.Path) -> list[dict]:
    data = json.loads(lock.read_text(encoding="utf-8"))
    rows = []
    for path, info in (data.get("packages") or {}).items():
        if not path:                       # 루트 프로젝트 자신
            continue
        name = info.get("name") or path.split("node_modules/")[-1]
        lic = info.get("license")
        if isinstance(lic, dict):
            lic = lic.get("type")
        if isinstance(lic, list):
            lic = " OR ".join(x.get("type", str(x)) if isinstance(x, dict) else str(x) for x in lic)
        lic = lic or "UNKNOWN"
        rows.append({"eco": "npm", "name": name, "version": info.get("version", "?"), "installed": None, "license": lic,
                     "category": classify(lic), "dev": bool(info.get("dev") or info.get("devOptional"))})
    return rows


def render(py: list[dict], npm: list[dict]) -> str:
    allr = py + npm
    cnt = {e: Counter(r["category"] for r in rs) for e, rs in (("python", py), ("npm", npm))}
    lic_counts = Counter(r["license"] for r in allr)
    flagged = [r for r in allr if r["category"] != "허용형"]
    out = ["# 의존성 라이선스 인벤토리 (자동 생성)", "",
           "> `python scripts/license_inventory.py` 가 만든 파일입니다. **직접 고치지 마세요.** 기계적 1차 분류이며 법률 판단이 아닙니다.",
           "> 이 저장소의 라이선스는 Apache-2.0(`LICENSE`)입니다. 이 표는 의존성에 그와 맞지 않는 라이선스가 없는지 보는 자료입니다.", "",
           "## 범위와 방법",
           "- Python: `requirements.lock` 의 모든 핀 %d개. 설치된 패키지 메타데이터(License-Expression → Classifier → License)를 읽음. 설치되지 않아 못 읽은 것은 `불명`으로 표시." % len(py),
           "- npm: `frontend/package-lock.json` 의 모든 항목 %d개(lock 이 dev 로 표시하지 않은 것 %d, 표시한 것 %d). lock 의 `license` 필드를 읽음." % (len(npm), sum(not r["dev"] for r in npm), sum(r["dev"] for r in npm)),
           "- 포함하지 않은 것: 컨테이너 베이스 이미지의 OS 패키지, 선택 설치 구성요소(LiteLLM·Langfuse·관측 스택 서버), 데이터셋. 이들은 아래 '이 표가 다루지 않는 것' 참고.",
           "- `requirements.lock` 에는 시험·도구 패키지(pytest 계열 등)도 들어 있어 런타임 배포물보다 넓은 범위입니다. npm 의 'dev 표시'는 lock 이 그렇게 적은 것만이며, 표시가 없어도 빌드 도구의 선택 의존(peer)일 수 있습니다.",
           "- 분류: 허용형(MIT/BSD/Apache/ISC/PSF·CC-BY 데이터 등; CC-BY 는 **저작자 표시 의무**가 있어 NOTICE 대상) · 약한 copyleft(LGPL/MPL/EPL 등) · 강한 copyleft·비상업(GPL/AGPL/SSPL/NC 등) · 불명. `A OR B` 식은 보수적으로 더 위험한 쪽으로 분류했습니다.", "",
           "## 요약", "", "| 구분 | 허용형 | 약한 copyleft | 강한 copyleft·비상업 | 불명 | 합계 |", "|---|---|---|---|---|---|"]
    for e, rs in (("Python", py), ("npm", npm)):
        c = cnt[e.lower()]
        out.append(f"| {e} | " + " | ".join(str(c.get(k, 0)) for k in CATS) + f" | {len(rs)} |")
    out += ["", "### 라이선스 표기별 개수 (상위)", "", "| 표기 | 개수 | 분류 |", "|---|---|---|"]
    for lic, n in lic_counts.most_common(25):
        out.append(f"| `{lic}` | {n} | {classify(lic)} |")
    out += ["", "## 검토가 필요한 항목 (허용형이 아닌 것 %d개)" % len(flagged), ""]
    if flagged:
        out += ["| 생태계 | 패키지 | 버전 | 라이선스 표기 | 분류 | lock 의 dev 표시 |", "|---|---|---|---|---|---|"]
        order = {c: i for i, c in enumerate(["강한 copyleft·비상업", "약한 copyleft", "불명", "허용형"])}
        for r in sorted(flagged, key=lambda r: (order[r["category"]], r["eco"], r["name"])):
            out.append(f"| {r['eco']} | {r['name']} | {r['version']} | `{r['license']}` | {r['category']} | {'예' if r['dev'] else '아니오'} |")
    else:
        out.append("없음.")
    strong = [r for r in allr if r["category"] == "강한 copyleft·비상업"]
    out += ["", "## 읽는 법 (go/no-go 체크리스트와의 연결)", "",
            f"- GPL/AGPL/SSPL/비상업 라이선스: **{len(strong)}개**" + (" — 즉시 검토(블로커 후보)." if strong else " (이 기계 분류 기준, 인벤토리 범위 안)."),
            "- 약한 copyleft(예: `psycopg` LGPL-3.0)는 링크·패키징 방식에 따라 의무가 달라지므로 `docs/license-notes.md` 의 항목으로 사람이 확인해야 합니다.",
            "- `불명` 은 라이선스 필드가 비었거나 인식하지 못한 표기입니다. 패키지 소스·저장소에서 직접 확인해야 하며, 확인 전에는 허용형으로 간주하지 마세요.", "",
            "## 이 표가 다루지 않는 것 (별도 확인 필요)",
            "- 컨테이너 이미지의 OS 패키지(`python:3.12-slim`, `postgres:17`, `node:24-slim`, `nginxinc/nginx-unprivileged`)와 이미지에 번들된 라이브러리(예: `psycopg[binary]` 가 포함하는 libpq·OpenSSL). 게시 워크플로가 만드는 SBOM(syft)이 이 범위를 채우는 도구입니다 — **아직 실제 게시를 하지 않아** SBOM 은 없습니다.",
            "- 선택 구성요소(LiteLLM·Langfuse·DeepEval 은 설치 시 별도, Grafana·Loki·Tempo 등 관측 서버): ARG 배포물에 포함되지 않는 별도 설치물이라는 전제이며, 그 전제와 각 제품의 현재 라이선스는 사람이 확인해야 합니다(이슈 #45 방향 변경: 런타임 의존을 줄이는 중).",
            "- 전이 의존성의 이중 라이선스 선택(`A OR B` 중 무엇을 채택하는지)과 NOTICE 요구사항, 저작권 고지 문구.", "",
            "## 전체 목록", "", "<details><summary>펼치기 (%d개)</summary>" % len(allr), "",
            "| 생태계 | 패키지 | 버전 | 라이선스 표기 | 분류 | lock 의 dev 표시 |", "|---|---|---|---|---|---|"]
    for r in sorted(allr, key=lambda r: (r["eco"], r["name"].lower())):
        out.append(f"| {r['eco']} | {r['name']} | {r['version']} | `{r['license']}` | {r['category']} | {'예' if r['dev'] else '아니오'} |")
    out += ["", "</details>", ""]
    return "\n".join(out)


def build() -> str:
    return render(python_rows(ROOT / "requirements.lock"), npm_rows(ROOT / "frontend" / "package-lock.json"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="docs/license-inventory.md 가 최신인지만 확인한다")
    a = ap.parse_args(argv)
    text = build()
    if a.check:
        cur = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if cur.replace("\r\n", "\n") != text.replace("\r\n", "\n"):
            print("docs/license-inventory.md 가 최신이 아니다: python scripts/license_inventory.py", file=sys.stderr)
            return 1
        print("최신")
        return 0
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
