"""scripts/license_inventory.py 시험(#6): 분류 규칙, npm lock 파싱, 설치되지 않은 핀을 숨기지 않는지.
생성된 docs/license-inventory.md 의 최신 여부는 시험하지 않는다(lock 이 Windows 기준이라 Linux 에서는 설치되는 패키지 집합이 달라 결과가 다를 수 있다)."""
import importlib.util
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("license_inventory", ROOT / "scripts" / "license_inventory.py")
li = importlib.util.module_from_spec(spec)
spec.loader.exec_module(li)


@pytest.mark.parametrize("expr,cat", [
    ("MIT", "허용형"), ("Apache-2.0", "허용형"), ("BSD-3-Clause", "허용형"), ("PSF-2.0", "허용형"), ("CC-BY-4.0", "허용형"), ("CC0-1.0", "허용형"),
    ("LGPL-3.0-only", "약한 copyleft"), ("MPL-2.0", "약한 copyleft"), ("MPL-2.0 AND MIT", "약한 copyleft"),
    ("GPL-3.0-or-later", "강한 copyleft·비상업"), ("AGPL-3.0", "강한 copyleft·비상업"), ("SSPL-1.0", "강한 copyleft·비상업"),
    ("CC-BY-NC-4.0", "강한 copyleft·비상업"), ("Business Source License 1.1", "강한 copyleft·비상업"),
    ("GPL-2.0 WITH Classpath-exception-2.0", "강한 copyleft·비상업"),         # 예외 조항이 있어도 보수적으로 상위 위험군
    ("MIT OR GPL-3.0", "강한 copyleft·비상업"),                               # 선택권이 있어도 보수적으로
    ("UNKNOWN", "불명"), ("", "불명"), ("Proprietary-Weird-1.0", "불명"),
])
def test_classification(expr, cat):
    assert li.classify(expr) == cat


def test_lgpl_is_not_mistaken_for_strong_copyleft():
    assert li.classify("LGPL-2.1-or-later") == "약한 copyleft"          # 'GPL' 부분 문자열 오탐 방지


def test_npm_lock_parsing_keeps_unknown_and_handles_object_and_list_forms(tmp_path):
    lock = tmp_path / "package-lock.json"
    lock.write_text(json.dumps({"packages": {
        "": {"name": "root", "license": "GPL-3.0"},                           # 루트는 제외
        "node_modules/a": {"version": "1.0.0", "license": "MIT"},
        "node_modules/b": {"version": "2.0.0"},                               # 필드 없음 → 불명으로 남긴다
        "node_modules/c": {"version": "3.0.0", "license": {"type": "ISC"}},
        "node_modules/d": {"version": "4.0.0", "license": ["MIT", "Apache-2.0"], "dev": True},
    }}), encoding="utf-8")
    rows = {r["name"]: r for r in li.npm_rows(lock)}
    assert set(rows) == {"a", "b", "c", "d"}
    assert rows["b"]["category"] == "불명" and rows["c"]["license"] == "ISC" and rows["d"]["dev"] is True


def test_python_rows_do_not_hide_packages_that_are_not_installed(tmp_path):
    lock = tmp_path / "requirements.lock"
    lock.write_text("# comment\nthis-package-does-not-exist-xyz==1.0\npytest==9.1.1\n", encoding="utf-8")
    rows = {r["name"]: r for r in li.python_rows(lock)}
    assert rows["this-package-does-not-exist-xyz"]["category"] == "불명" and rows["this-package-does-not-exist-xyz"]["installed"] is None
    assert "pytest" in rows


def test_render_lists_flagged_items_and_states_the_scope(tmp_path):
    md = li.render([{"eco": "python", "name": "x", "version": "1", "installed": "1", "license": "LGPL-3.0-only", "category": "약한 copyleft", "dev": False}],
                   [{"eco": "npm", "name": "y", "version": "2", "installed": None, "license": "MIT", "category": "허용형", "dev": True}])
    assert "법률 판단이 아닙니다" in md and "Apache-2.0(`LICENSE`)" in md and "| python | x | 1 |" in md
    assert "이 표가 다루지 않는 것" in md
