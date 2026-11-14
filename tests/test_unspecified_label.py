"""unspecified_failure 라벨 체계와 래퍼-only 탐지기."""
import pytest

from arg.datasets import labels, unspecified as U

EXIT1 = "##[error]Process completed with exit code 1."


def test_taxonomy_has_14_labels_with_unspecified_distinct_from_other():
    assert len(labels.LABELS) == 14 and len(set(labels.LABELS)) == 14
    assert "unspecified_failure" in labels.TAXONOMY and "other" in labels.TAXONOMY
    assert labels.TAXONOMY["unspecified_failure"] != labels.TAXONOMY["other"]


def test_exit_code_only_is_candidate():
    log = "##[group]Run npm test\nnpm test\nshell: /usr/bin/bash -e {0}\nenv:\n  CI: true\n##[endgroup]\n" + EXIT1
    v = U.classify(log)
    assert v.wrapper_only and v.wrapper_lines and not v.signal_lines


def test_env_block_with_error_looking_values_is_not_a_cause():
    log = "##[group]Run x\nenv:\n  LAST_ERROR: none\n  FAILED_JOBS: 0\n##[endgroup]\n" + EXIT1
    assert U.classify(log).wrapper_only


def test_npm_help_text_then_exit_code_is_candidate():
    log = "npm error Include the workspace root when workspaces are enabled for a command.\nnpm error\nnpm error Run \"npm help ci\" for more info\n" + EXIT1
    assert U.classify(log).wrapper_only


@pytest.mark.parametrize("log", [
    "npm error code ERESOLVE\nnpm error Could not resolve dependency\n" + EXIT1,   # 원인 줄이 있으면 그 원인
    "FAIL src/a.test.ts\n  ✕ adds\n" + EXIT1,                                       # 테스트 실패 출력
    "##[error]internal/cli/x.go:306:2: Platform redeclared\n" + EXIT1,              # ##[error] 원인 줄
    "curl: (6) Could not resolve host: example.com\n" + EXIT1,
    "Error: ENOENT: no such file or directory, open 'a.json'\n" + EXIT1,
    "    at Object.<anonymous> (/work/a.js:3:9)\n" + EXIT1,
])
def test_cause_line_means_not_candidate(log):
    assert not U.classify(log).wrapper_only


def test_no_wrapper_line_is_not_candidate():
    assert not U.classify("##[group]Run x\nhello\n##[endgroup]\n").wrapper_only


def test_gradle_wrapper_only_vs_with_test_output():
    only = "> Task :app:test FAILED\nFAILURE: Build failed with an exception.\n* What went wrong:\nExecution failed for task ':app:test'.\n"
    assert U.classify(only).wrapper_only
    with_tests = "FooTest > adds() FAILED\n    AssertionError: expected 2 but was 3\n" + only
    assert not U.classify(with_tests).wrapper_only
