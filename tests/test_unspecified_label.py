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


def test_label_set_unchanged_and_boundaries_documented():
    """경계 문구 보강(2026-11-15)은 새 라벨 없이 정의만 바꾼다: 14종 그대로, 경계 표의 라벨은 체계 안에 있고 문서에 실려 있다."""
    import pathlib
    from arg.datasets import labels
    assert len(labels.LABELS) == 14
    assert labels.LABELS == tuple(labels.TAXONOMY)
    for text, label, _ex in labels.BOUNDARIES:
        for part in [x.strip() for x in label.replace("(", " ").replace(")", " ").split(" 또는 ")]:
            if part and part.isidentifier():
                assert part in labels.TAXONOMY, label
    doc = (pathlib.Path(__file__).resolve().parents[1] / "docs" / "labels.md").read_text(encoding="utf-8")
    for name in labels.LABELS:
        assert name in doc, name
    assert "Request failed" in doc and "프롬프트 반영 제안" in doc
    # 사용자 결정 두 가지(2026-11-15): 에러가 여러 개/exit code 1 만 → unspecified_failure, 에러와 warning 이 함께 있으면 에러 우선
    texts = " ".join(t + l for t, l, _ in labels.BOUNDARIES)
    assert "여러 개" in texts and "exit code 1" in texts and "에러 우선" in texts
    assert "에러가 우선" in doc and "에러가 여러 개" in doc
    # C안(2026-11-15): 도구·정책이 실패 내용을 설명하면 other, 종료 코드뿐이면 unspecified_failure(판단 순서도 포함)
    c = [(t, l) for t, l, _ in labels.BOUNDARIES if t.startswith("[C안]")]
    assert {l for _, l in c} == {"other", "unspecified_failure"}
    assert "판단 순서도" in doc and "C안" in doc
    assert "설명" in labels.TAXONOMY["other"] and "설명" in labels.TAXONOMY["unspecified_failure"]
    assert len(labels.LABELS) == 14


def test_taxonomy_strings_not_used_by_prompts():
    """TAXONOMY/BOUNDARIES 는 모델 프롬프트에 쓰이지 않는다(바꿔도 기존 벤치마크 비교 가능성이 유지된다)."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    for f in (root / "arg").rglob("*.py"):
        if f.name == "labels.py":
            continue
        assert "TAXONOMY" not in f.read_text(encoding="utf-8"), f
