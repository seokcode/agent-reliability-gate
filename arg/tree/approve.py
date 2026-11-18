"""트리 승인 기록: 트리 지문, 승인자, 시각(`arg policy approve` 방식).

승인 안 된 트리(또는 승인 뒤 내용이 바뀐 트리)로 실행하면 **경고만 표시하고 판정은 차단하지 않는다**(11/16 결정).
승인 기록은 트리 파일 옆 `<트리>.approval.json` 한 줄 객체이고, 저장소 이력으로 남는다.
"""
from __future__ import annotations

import json
import pathlib
import time

from .schema import Tree, digest, load


def approval_path(tree_path) -> pathlib.Path:
    p = pathlib.Path(tree_path)
    return p.with_name(p.name + ".approval.json")


def approve(tree_path, approver: str, now: float | None = None) -> dict:
    if not approver.strip():
        raise ValueError("승인자 이름이 필요하다")
    tree = load(tree_path)
    rec = {"tree_digest": digest(tree), "approver": approver.strip(), "approved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now or time.time()))}
    approval_path(tree_path).write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return rec


def status(tree: Tree, tree_path) -> dict:
    """{approved, warning}. 기록이 없거나 지문이 다르면 approved False 와 경고 문구."""
    ap = approval_path(tree_path)
    if not ap.exists():
        return {"approved": False, "warning": "승인되지 않은 초안 트리다(경고만 표시, 판정은 막지 않는다)"}
    try:
        rec = json.loads(ap.read_text(encoding="utf-8"))
    except ValueError:
        return {"approved": False, "warning": "승인 기록을 읽을 수 없다(경고만 표시)"}
    d = digest(tree)
    if rec.get("tree_digest") != d:
        return {"approved": False, "warning": f"승인 뒤 트리가 바뀌었다(승인 {rec.get('tree_digest')}, 현재 {d}). 다시 승인해야 한다(경고만 표시)",
                "approval": rec}
    return {"approved": True, "warning": None, "approval": rec}
