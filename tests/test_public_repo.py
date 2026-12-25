"""공개 저장소에서 처음 온 사용자가 쓰는 경로와, 외부 PR 이 우리 장비에서 돌지 않는다는 조건을 지킨다."""
import importlib.util
import pathlib
import re
import shutil
import subprocess
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _workflows():
    for p in sorted((ROOT / ".github/workflows").glob("*.yml")):
        yield p.name, yaml.safe_load(p.read_text(encoding="utf-8"))


def test_pull_request_jobs_never_use_a_self_hosted_runner():
    # 공개 저장소에서는 누구나 PR 로 워크플로 코드를 돌릴 수 있다. 자체 러너는 그 코드에 우리 장비를 내준다.
    bad = []
    for name, wf in _workflows():
        on = wf.get("on", wf.get(True))
        if "pull_request" not in on and "pull_request_target" not in on:
            continue
        bad += [f"{name}:{job}" for job, spec in wf["jobs"].items() if "self-hosted" in str(spec["runs-on"])]
    assert bad == []


def test_user_template_compare_and_gate_step_reaches_a_decision(tmp_path):
    wf = yaml.safe_load((ROOT / "templates/workflows/arg-pr-eval-entry.yml").read_text(encoding="utf-8"))
    script = next(s["run"] for s in wf["jobs"]["eval"]["steps"] if s.get("name") == "compare and gate")
    (tmp_path / "out").mkdir()
    (tmp_path / "base/policies").mkdir(parents=True)
    for ref in ("base", "head"):
        shutil.copy(ROOT / f"tests/fixtures/{ref}.json", tmp_path / f"out/{ref}.json")
    shutil.copy(ROOT / "policies/default.yaml", tmp_path / "base/policies/default.yaml")
    script = f'arg() {{ "{sys.executable}" -m arg.cli "$@"; }}\n' + script
    r = subprocess.run(["bash", "-e", "-c", script], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8",
                       env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1", "PATH": "/usr/bin:/bin"})
    assert "ARG release 결정: FAIL" in r.stdout, r.stdout[-500:] + r.stderr[-500:]
    assert r.returncode == 1


def test_compare_rejects_out_instead_of_making_a_directory(tmp_path):
    fx = ROOT / "tests/fixtures"
    r = subprocess.run([sys.executable, "-m", "arg.cli", "compare", str(fx / "base.json"), str(fx / "head.json"), "--out", "cmp.json"],
                       cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", env={"PYTHONPATH": str(ROOT), "PYTHONUTF8": "1"})
    assert r.returncode == 2
    assert not (tmp_path / "cmp.json").exists()


def test_try_it_gives_a_login_that_the_web_screen_accepts(tmp_path, monkeypatch, capsys):
    # 웹 로그인은 아이디·비밀번호만 받는다(#113). 토큰만 주면 체험 사용자가 화면에 들어갈 수 없다.
    spec = importlib.util.spec_from_file_location("try_it", ROOT / "scripts/try_it.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    calls = []

    def fake_sh(*cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(m, "sh", fake_sh)
    monkeypatch.setattr(m, "wait_http", lambda *a, **k: None)
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    monkeypatch.setattr(m.shutil, "which", lambda c: c)
    monkeypatch.setattr(m, "STATE", tmp_path / ".try_it")
    monkeypatch.setattr(sys, "argv", ["try_it.py"])
    assert m.main() == 0
    api = next(c for c in calls if m.API in c and "-d" in c)
    assert "ARG_INSECURE_COOKIES=1" in api          # http://127.0.0.1 에서 세션 쿠키가 저장되려면 필요하다
    admin = next(c for c in calls if "create-admin" in c)
    out = capsys.readouterr().out
    assert admin[admin.index("--email") + 1] in out
    assert "토큰을 붙여 넣" not in out


def test_repository_and_image_addresses_name_one_owner():
    # 저장소를 조직으로 옮겼다. 옛 소유자 주소가 남으면 게시가 거부되고 설치 때 이미지를 받지 못한다.
    pattern = re.compile(r"ghcr\.io/([\w-]+)/(?=arg-|\$|\*|<)|github\.com/([\w-]+)/agent-reliability-gate")
    tracked = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    owners = {}
    for name in filter(None, tracked.split("\0")):
        path = ROOT / name
        if path.is_file():
            for m in pattern.finditer(path.read_text(encoding="utf-8", errors="ignore")):
                owners.setdefault(m[1] or m[2], set()).add(name)
    assert set(owners) == {"cloudbro4-arg"}, owners


def test_license_is_apache_2_and_ships_with_the_package_and_images():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Apache License" in text and "Version 2.0, January 2004" in text
    notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
    assert "LogChunks" in notice and "CC BY 4.0" in notice      # 제3자 데이터는 Apache 가 아니다
    assert 'license = "Apache-2.0"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    for name in ("Dockerfile", "Dockerfile.web"):
        docker = (ROOT / "deploy" / "docker" / name).read_text(encoding="utf-8")
        assert re.search(r"^COPY .*\bLICENSE NOTICE\b", docker, re.M), name
