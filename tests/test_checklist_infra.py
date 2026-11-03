"""이미지(Dockerfile)·웹 서버 설정의 결정적 규칙(T1, 이슈 #148). 파일 전체를 보는 규칙이라 한 줄 코퍼스 대신 파일 단위 시험을 쓴다. 모델 호출 없음."""
import pathlib

import pytest

from arg import checklist as ck, diffparse, infra_rules as ir
from tests.test_checklist import item, mkdiff, run_on

ROOT = pathlib.Path(__file__).resolve().parents[1]
GOOD_NGINX = """server {
  listen 8080;
  add_header Content-Security-Policy "default-src 'self'; frame-ancestors 'none'" always;
  add_header X-Content-Type-Options nosniff always;
  add_header Referrer-Policy no-referrer always;
}
"""


def new_file(path, text):
    """새 파일 diff — root 없이도 전체 텍스트를 복원할 수 있다."""
    return mkdiff(path, text.rstrip("\n").split("\n"), status="added")


# ---------------------------------------------------------------- 웹 서버 설정
def test_nginx_missing_core_headers_are_flagged_with_names():
    res = run_on(new_file("deploy/nginx.conf", "server {\n  listen 8080;\n  add_header X-Content-Type-Options nosniff always;\n}\n"))
    it = item(res, "web_headers_core")
    assert it["status"] == "fail" and it["severity"] == "warn"
    txt = " ".join(f["excerpt"] for f in it["findings"])
    assert "Content-Security-Policy" in txt and "Referrer-Policy" in txt and "프레임 삽입 방어" in txt and "X-Content-Type-Options" not in txt
    assert res["decision"] == "warn"


def test_complete_nginx_config_passes_and_csp_frame_ancestors_replaces_x_frame_options():
    res = run_on(new_file("deploy/nginx.conf", GOOD_NGINX))
    assert item(res, "web_headers_core")["status"] == "pass"
    no_csp_frame = GOOD_NGINX.replace("; frame-ancestors 'none'", "")
    assert item(run_on(new_file("deploy/nginx.conf", no_csp_frame)), "web_headers_core")["status"] == "fail"
    with_xfo = no_csp_frame.replace("}\n", "  add_header X-Frame-Options DENY;\n}\n")
    assert item(run_on(new_file("deploy/nginx.conf", with_xfo)), "web_headers_core")["status"] == "pass"


def test_hsts_is_required_only_when_the_config_terminates_tls():
    plain = run_on(new_file("deploy/nginx.conf", GOOD_NGINX))
    assert item(plain, "web_headers_hsts")["status"] == "pass"                       # 평문 8080: HSTS 가 의미 없다
    tls = GOOD_NGINX.replace("listen 8080;", "listen 443 ssl;\n  ssl_certificate /etc/x.pem;")
    assert item(run_on(new_file("deploy/nginx.conf", tls)), "web_headers_hsts")["status"] == "fail"
    assert item(run_on(new_file("deploy/nginx.conf", tls.replace("}\n", "  add_header Strict-Transport-Security \"max-age=63072000\" always;\n}\n"))), "web_headers_hsts")["status"] == "pass"


def test_commented_headers_do_not_count_and_deprecated_and_extra_are_info_only():
    text = GOOD_NGINX.replace("  add_header Referrer-Policy no-referrer always;\n", "  # add_header Referrer-Policy no-referrer;\n  add_header X-XSS-Protection \"1; mode=block\";\n")
    res = run_on(new_file("deploy/nginx.conf", text))
    assert item(res, "web_headers_core")["status"] == "fail"                         # 주석 처리된 Referrer-Policy 는 없는 것
    dep = item(res, "web_headers_deprecated")
    assert dep["status"] == "fail" and dep["severity"] == "info" and dep["findings"][0]["line"] > 0
    assert item(res, "web_headers_extra")["severity"] == "info"


def test_apache_header_directives_are_understood():
    conf = 'Header always set Content-Security-Policy "default-src \'self\'; frame-ancestors \'none\'"\nHeader set X-Content-Type-Options nosniff\nHeader always set Referrer-Policy no-referrer\n'
    assert item(run_on(new_file("deploy/httpd.conf", conf)), "web_headers_core")["status"] == "pass"


def test_non_web_config_files_are_not_applicable():
    res = run_on(mkdiff("src/a.py", ["x = 1"]))
    assert item(res, "web_headers_core")["status"] == "na" and item(res, "image_healthcheck")["status"] == "na"
    assert res["domains"]["web_hardening"]["na"] == 4 and res["domains"]["image_hygiene"]["na"] == 5


# ---------------------------------------------------------------- Dockerfile
def test_healthcheck_rule_and_none_does_not_count():
    assert item(run_on(new_file("Dockerfile", "FROM python:3.12\nUSER 1000\nCMD [\"x\"]")), "image_healthcheck")["status"] == "fail"
    assert item(run_on(new_file("Dockerfile", "FROM python:3.12\nHEALTHCHECK CMD true\nUSER 1000")), "image_healthcheck")["status"] == "pass"
    assert item(run_on(new_file("Dockerfile", "FROM python:3.12\nHEALTHCHECK NONE\nUSER 1000")), "image_healthcheck")["status"] == "fail"


def test_nonroot_rule_handles_inheritance_builders_and_unprivileged_bases():
    multi = "FROM python:3.12 AS base\nUSER 10001\nFROM base AS api\nCMD [\"x\"]\nFROM base AS eval\nENTRYPOINT [\"y\"]"
    assert item(run_on(new_file("Dockerfile", multi)), "image_nonroot_user")["status"] == "pass"                   # 두 최종 단계가 USER 를 상속
    root_final = "FROM python:3.12\nCMD [\"x\"]"
    assert item(run_on(new_file("Dockerfile", root_final)), "image_nonroot_user")["status"] == "fail"
    explicit_root = "FROM python:3.12\nUSER root\nCMD [\"x\"]"
    assert item(run_on(new_file("Dockerfile", explicit_root)), "image_nonroot_user")["status"] == "fail"
    builder_then_unprivileged = "FROM node:24 AS build\nRUN npm ci\nFROM nginxinc/nginx-unprivileged:1.29\nCOPY --from=build /w/dist /usr/share/nginx/html"
    assert item(run_on(new_file("Dockerfile.web", builder_then_unprivileged)), "image_nonroot_user")["status"] == "pass"   # 빌더 단계는 최종 이미지가 아니다
    root_override = multi.replace("FROM base AS api", "FROM base AS api\nUSER 0")
    assert item(run_on(new_file("Dockerfile", root_override)), "image_nonroot_user")["status"] == "fail"


def test_base_digest_add_vs_copy_and_apt_update_rules():
    df = "FROM python:3.12@sha256:" + "a" * 64 + "\nADD app.py /app/\nADD https://x.example.test/a.sh /a.sh\nADD data.tar.gz /d/\nRUN apt-get update\nRUN apt-get update && apt-get install -y curl\nUSER 1\nHEALTHCHECK CMD true"
    res = run_on(new_file("Dockerfile", df))
    assert item(res, "image_base_digest")["status"] == "pass"
    add = item(res, "image_add_instead_of_copy")
    assert add["status"] == "fail" and len(add["findings"]) == 1 and add["findings"][0]["line"] == 2             # URL·압축 파일 ADD 는 허용
    apt = item(res, "image_apt_update_alone")
    assert apt["status"] == "fail" and [f["line"] for f in apt["findings"]] == [5]
    assert item(run_on(new_file("Dockerfile", "FROM python:3.12\nUSER 1\nHEALTHCHECK CMD true")), "image_base_digest")["status"] == "fail"   # 태그만 고정 -> info 발견
    assert item(run_on(new_file("Dockerfile", "FROM python:3.12\nUSER 1\nHEALTHCHECK CMD true")), "image_base_digest")["severity"] == "info"


def test_line_continuations_and_stage_aliases_do_not_confuse_the_rules():
    df = "FROM python:3.12 AS base\nRUN apt-get update \\\n    && apt-get install -y curl\nUSER 1\nFROM base\nHEALTHCHECK CMD true"
    res = run_on(new_file("Dockerfile", df))
    assert item(res, "image_apt_update_alone")["status"] == "pass"                  # 줄 이음 뒤의 install 을 같은 RUN 으로 본다
    assert item(res, "image_base_digest")["status"] == "fail" and len(item(res, "image_base_digest")["findings"]) == 1   # 별칭 FROM base 는 외부 이미지가 아니다


# ---------------------------------------------------------------- 파일 전체 읽기: 수정된 파일과 안전
def modified(path):
    return mkdiff(path, ["# touched"], status="modified")


def test_modified_file_without_root_is_not_run_not_silently_passed(tmp_path):
    res = ck.run(diffparse.parse(modified("deploy/nginx.conf")), ck.load(), root=None)
    it = item(res, "web_headers_core")
    assert it["status"] == "not_run" and "--root" in it["note"]
    assert "web_headers_core" in res["coverage"]["not_run"]                          # 점검하지 못한 것은 통과가 아니라 미실행으로 드러난다


def test_modified_file_is_read_in_full_from_root(tmp_path):
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "nginx.conf").write_text(GOOD_NGINX, encoding="utf-8")
    res = ck.run(diffparse.parse(modified("deploy/nginx.conf")), ck.load(), root=tmp_path)
    assert item(res, "web_headers_core")["status"] == "pass"
    (tmp_path / "deploy" / "nginx.conf").write_text("server { listen 8080; }", encoding="utf-8")
    assert item(ck.run(diffparse.parse(modified("deploy/nginx.conf")), ck.load(), root=tmp_path), "web_headers_core")["status"] == "fail"


def test_paths_in_a_diff_cannot_make_the_checker_read_files_outside_root(tmp_path):
    secret = tmp_path / "secret.conf"
    secret.write_text("server { add_header X-Secret-Marker leak; }", encoding="utf-8")
    root = tmp_path / "repo"
    root.mkdir()
    for evil in ("../secret.conf", "deploy/../../secret.conf", str(secret)):
        d = mkdiff("x/nginx.conf", ["x"], status="modified").replace("x/nginx.conf", evil.replace("\\", "/"))
        res = ck.run(diffparse.parse(d), ck.load(), root=root)
        blob = str(res)
        assert "X-Secret-Marker" not in blob and "leak" not in blob, evil
    assert ck.file_text(diffparse.FileDiff(path="../secret.conf"), {"_root": root}) is None


def test_oversized_files_are_not_read(tmp_path):
    (tmp_path / "nginx.conf").write_text("a" * (ck.MAX_FILE_BYTES + 1), encoding="utf-8")
    assert ck.file_text(diffparse.FileDiff(path="nginx.conf"), {"_root": tmp_path}) is None


# ---------------------------------------------------------------- 실제 파일(이 저장소의 deploy/docker)
def test_the_projects_own_container_and_web_files_give_the_expected_findings():
    paths = ["deploy/docker/Dockerfile", "deploy/docker/Dockerfile.web", "deploy/docker/nginx.conf"]
    diff = "".join(mkdiff(p, ["# touched"], status="modified") for p in paths)
    res = ck.run(diffparse.parse(diff), ck.load(), root=ROOT)
    f = lambda i: [x["file"] for x in item(res, i)["findings"]]
    assert item(res, "image_nonroot_user")["status"] == "pass"                       # base 의 USER 10001 을 api/eval 이 상속, web 은 nginx-unprivileged
    assert f("image_healthcheck") == ["deploy/docker/Dockerfile.web"] or item(res, "image_healthcheck")["status"] == "pass"
    core = " ".join(x["excerpt"] for x in item(res, "web_headers_core")["findings"])
    assert "Content-Security-Policy" in core and "프레임 삽입 방어" in core and "X-Content-Type-Options" not in core and "Referrer-Policy" not in core
    assert item(res, "web_headers_hsts")["status"] == "pass"                         # 8080 평문 — HSTS 요구 없음
    assert item(res, "image_base_digest")["status"] == "fail" and item(res, "image_base_digest")["severity"] == "info"
    assert res["decision"] in ("warn", "pass")                                       # 차단하지 않는다


def test_web_hardening_and_image_hygiene_never_use_a_model():
    res = ck.run(diffparse.parse(new_file("Dockerfile", "FROM python:3.12")), ck.load(), judge=None)
    assert all(i["method"] == "builtin" for i in res["items"] if i["domain"] in ("image_hygiene", "web_hardening"))


@pytest.mark.parametrize("rule", ["web_headers_core", "web_headers_hsts", "web_headers_extra", "web_headers_deprecated"])
def test_unknown_rule_names_raise(rule):
    with pytest.raises(KeyError):
        ir.webconf_findings(rule + "_x", "")
