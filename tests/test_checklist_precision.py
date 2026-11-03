"""PR 점검 규칙의 정밀도·재현율 회귀(이슈 #138): 라벨 붙은 코퍼스 + 실제 변경 이력에서 나온 오탐 사례를 고정한다."""
import pytest

from arg import checklist as ck, diffparse
from tests.checklist_corpus import CORPUS, KNOWN_MISSES
from tests.test_checklist import item, mkdiff, run_on

CL = ck.load()


@pytest.mark.parametrize("iid,path,line,expect", CORPUS)
def test_corpus_item_fires_exactly_when_expected(iid, path, line, expect):
    got = item(ck.run(diffparse.parse(mkdiff(path, [line])), CL), iid)["status"] == "fail"
    if (iid, line) in KNOWN_MISSES:
        assert got != expect, f"알려진 한계가 고쳐졌다 — KNOWN_MISSES 에서 빼라: {KNOWN_MISSES[(iid, line)]}"
    else:
        assert got is expect, f"{iid} {path}: {line!r} (기대 {'지적' if expect else '통과'})"


def test_corpus_covers_most_rule_items():
    covered = {c[0] for c in CORPUS}
    rule_items = {i["id"] for i in CL["items"] if i["method"] != "llm" and i["id"] not in
                  {"code_large_change", "code_source_without_tests", "code_todo_markers", "ai_regression_evidence",
                   # 파일 전체를 보는 이미지·웹 규칙은 한 줄 코퍼스에 맞지 않아 tests/test_checklist_infra.py 가 파일 단위로 시험한다
                   "supply_chain_vuln_delta",           # 스캐너 보고서가 필요해 tests/test_vulnscan.py 가 시험한다
                   "image_healthcheck", "image_nonroot_user", "image_base_digest", "image_add_instead_of_copy", "image_apt_update_alone",
                   "web_headers_core", "web_headers_hsts", "web_headers_extra", "web_headers_deprecated"}}
    assert rule_items - covered == set(), f"코퍼스에 없는 규칙 항목: {sorted(rule_items - covered)}"


# ---- 실제 변경 이력(이 저장소 병합 73건)에 돌려 나온 오탐을 고정한다
def test_allow_marker_skips_intended_values():
    line = 'API_KEY = "sk_live_9aF3kLm2Qp7Zx8Vb4Nc1"  # pragma: allowlist secret'
    assert item(run_on(mkdiff("app/cfg.py", [line])), "sec_secret_in_diff")["status"] == "pass"
    assert item(run_on(mkdiff("app/cfg.py", [line.replace("pragma: allowlist secret", "arg: allow-secret")])), "sec_secret_in_diff")["status"] == "pass"


def test_test_files_ignore_weak_secret_shapes_but_not_structural_ones():
    weak = 'token = "arg_abcdefghijklmnop1234"'
    strong = "aws = 'AKIAABCDEFGHIJKLMNOP'"
    assert item(run_on(mkdiff("tests/test_a.py", [weak])), "sec_secret_in_diff")["status"] == "pass"
    assert item(run_on(mkdiff("tests/test_a.py", [strong])), "sec_secret_in_diff")["status"] == "fail"       # 구조가 뚜렷한 형식은 시험 파일에서도 지적
    assert item(run_on(mkdiff("app/a.py", [weak])), "sec_secret_in_diff")["status"] == "fail"


def test_unquoted_secret_in_config_is_flagged_and_masked():
    value = "Zk39fJq82LmPw0Xc7Hn"
    res = run_on(mkdiff("config/app.yaml", [f"db_password: {value}"]))
    assert item(res, "sec_secret_in_diff")["status"] == "fail"
    assert value not in str(res) and value not in ck.markdown(res)


def test_hardcode_secret_rule_is_not_used_for_code_assignments():
    res = run_on(mkdiff("arg/api/telemetry.py", ["self.metrics_token = metrics_token if metrics_token is not None else None"]))
    assert item(res, "sec_unsafe_patterns")["status"] == "pass"
    assert item(run_on(mkdiff("scripts/i.sh", ["echo $API_TOKEN"])), "sec_unsafe_patterns")["status"] == "fail"       # 출력 유도는 그대로 지적


def test_dockerfile_multistage_alias_is_not_an_untagged_image():
    assert item(run_on(mkdiff("deploy/Dockerfile", ["FROM base AS api", "FROM base AS eval"])), "sec_dockerfile_risks")["status"] == "pass"
    assert item(run_on(mkdiff("deploy/Dockerfile", ["FROM ubuntu"])), "sec_dockerfile_risks")["status"] == "fail"


def test_comment_and_docstring_lines_are_skipped_when_asked():
    assert item(run_on(mkdiff("arg/gen/expr.py", ['"""안전한 식 계산기. eval()을 쓰지 않는다']), ), "sec_code_exec")["status"] == "pass"
    assert item(run_on(mkdiff("a.py", ["# exec(code) is dangerous"])), "sec_code_exec")["status"] == "pass"
    assert item(run_on(mkdiff("a.py", ["x = eval(s)  # TODO"])), "sec_code_exec")["status"] == "fail"             # 줄 끝 주석은 코드를 가리지 못한다


def test_migrations_and_tests_are_outside_the_sql_and_cors_rules():
    assert item(run_on(mkdiff("migrations/versions/0001.py", ["op.execute(f'DROP TYPE {n}')"])), "sec_sql_string_building")["status"] == "pass"
    assert item(run_on(mkdiff("tests/test_x.py", ['allow_origins=["*"]'])), "sec_cors_wildcard")["status"] == "pass"


def test_test_files_do_not_count_as_agent_changes():
    assert item(run_on(mkdiff("tests/test_checklist.py", ["model: solar-pro4"])), "ai_regression_evidence")["status"] == "na"
    assert item(run_on(mkdiff("docs/models.md", ["model: solar-pro4"])), "ai_regression_evidence")["status"] == "na"
    assert item(run_on(mkdiff("prompts/p.txt", ["answer"])), "ai_regression_evidence")["status"] == "fail"        # 프롬프트 .txt 는 문서로 보지 않는다
    assert item(run_on(mkdiff("config/agent.yaml", ["model: solar-pro4"])), "ai_regression_evidence")["status"] == "fail"
