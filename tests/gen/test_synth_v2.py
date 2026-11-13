"""합성기 v2 시험(#207): 정식 라벨 unsupported·other 와 경계 쌍. 가장 중요한 것은 **v1(기본)이 바뀌지 않았다**는 고정 지문 시험이다.
모델 호출 없음."""
import hashlib
import json

import pytest

from arg import cli
from arg.datasets import build_real, label_report, logchunks
from arg.gen import synth


def _h(res):
    return hashlib.sha256(json.dumps(res["cases"], ensure_ascii=False, sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- v1 불변(승인된 데이터셋의 지문을 보존한다)
@pytest.mark.parametrize("seed,count,digest", [
    (3, 24, "476b9d06257c9f6892a3207dc71b8e52662f6d5724f1df83afa2d9f5d428d0dd"),
    (11, 400, "030aeee43224a16bd52396f4929e02129ef59bd9dd7898eb7dcca38f08bc8adc"),
    (4, 64, "bb1bf81adafc45bb85d464ef1f555c876461e6c80d9950c9b16256b468743e21"),
])
def test_v1_output_is_byte_for_byte_unchanged(seed, count, digest):
    # 변경 전 코드에서 뽑은 값. 이 시험이 깨지면 같은 시드의 케이스와 승인된 데이터셋 지문이 달라진 것이다.
    assert _h(synth.synthesize(seed, count)) == digest
    assert _h(synth.synthesize(seed, count, version=1)) == digest


def test_v1_has_eight_labels_and_no_new_label():
    r = synth.synthesize(11, 200)
    assert r["labels"] == synth.LABELS and len(r["labels"]) == 8
    assert not ({"unsupported", "other"} & {c["expected_root_cause"] for c in r["cases"]})
    assert r["meta"]["generator_version"] == 1 and all(c["generator"]["version"] == 1 for c in r["cases"])


# ---------------------------------------------------------------- v2
def test_v2_is_deterministic_balanced_and_reader_agrees_on_every_case():
    a, b = synth.synthesize(11, 1000, version=2), synth.synthesize(11, 1000, version=2)
    assert _h(a) == _h(b) and _h(synth.synthesize(12, 1000, version=2)) != _h(a)
    assert a["report"]["ok"] and not a["report"]["failures"]
    assert a["labels"] == synth.LABELS_V2 and len(a["labels"]) == 10
    assert set(a["meta"]["label_distribution"].values()) == {100}              # 10 라벨 균형
    assert a["meta"]["generator_version"] == 2 and all(c["generator"]["version"] == 2 for c in a["cases"])


def test_v2_differs_from_v1_for_the_same_seed():
    assert _h(synth.synthesize(11, 400, version=2)) != _h(synth.synthesize(11, 400, version=1))


def test_unknown_version_is_rejected():
    with pytest.raises(ValueError):
        synth.synthesize(1, 8, version=3)


def test_every_difficulty_tier_gets_the_new_labels_and_the_reader_still_agrees():
    r = synth.synthesize(5, 600, version=2)
    for lab in ("unsupported", "other"):
        tiers = {c["difficulty"] for c in r["cases"] if c["expected_root_cause"] == lab}
        assert tiers == {"easy", "mixed", "decoy"}
    assert r["report"]["ok"]


# ---------------------------------------------------------------- 경계: 독립 판독기가 겉모습이 비슷한 줄을 정확히 가른다
@pytest.mark.parametrize("line,label", [
    ("HTTPError: 401 Unauthorized from https://upload.pypi.org/legacy/", "missing_secret_or_config"),        # 자격 증명이 없음·틀림
    ("##[error]Bad credentials - https://docs.github.com/rest", "missing_secret_or_config"),
    ('Error response from daemon: Get "https://x/v2/": unauthorized: personal access token is expired', "missing_secret_or_config"),
    ("HTTPError: 403 Forbidden from https://upload.pypi.org/legacy/", "permission_denied"),                  # 인정되나 권한이 모자람
    ("##[error]HttpError: Resource not accessible by integration", "permission_denied"),
    ("401 Unauthorized: access token has insufficient scopes", "permission_denied"),                           # 401 이어도 scope 부족이면 권한
    ("#14 ERROR: failed to push r/x:1: denied: unsupported manifest media type application/vnd.oci.image.index.v1+json", "unsupported"),  # denied 함정
    ("##[error]The version '3.8' with architecture 'x64' was not found for Ubuntu 26.04.", "unsupported"),
    ("Error response from daemon: Docker Image Format v1 and Docker Image manifest version 2, schema 1 support is disabled.", "unsupported"),
    ("12 files would be reformatted, 31 files already formatted", "other"),
    ("37 vulnerabilities found", "other"),
    ("##[error]Unable to download artifact(s): Artifact not found for name: coverage-html", "other"),
])
def test_v2_reader_separates_look_alike_lines(line, label):
    assert synth.read_cause(line, version=2) == {label}


def test_v1_reader_is_unchanged_for_old_signatures():
    assert synth.read_cause("npm ERR! code ERESOLVE") == {"dependency_conflict"}
    assert synth.read_cause("anything") == set()


def test_warning_prefixed_trap_lines_are_ignored_in_v2_too():
    log = "warning: HTTPError: 403 Forbidden from https://x/ (ignored)\n##[error]Unable to download artifact(s): Artifact not found for name: a"
    assert synth.read_cause(log, version=2) == {"other"}


# ---------------------------------------------------------------- CLI · 데이터 도구 라벨 목록
def test_cli_synth_version_option(tmp_path):
    assert cli.main(["gen", "synth", "--seed", "3", "--count", "20", "--synth-version", "2", "--out-dir", str(tmp_path / "v2"), "--name", "s", "--yes"]) == 0
    assert json.loads((tmp_path / "v2" / "labels.json").read_text(encoding="utf-8")) == synth.LABELS_V2
    assert cli.main(["gen", "synth", "--seed", "3", "--count", "24", "--out-dir", str(tmp_path / "v1"), "--name", "s", "--yes"]) == 0
    assert json.loads((tmp_path / "v1" / "labels.json").read_text(encoding="utf-8")) == synth.LABELS      # 기본은 8종(하위 호환)


def test_unsupported_is_an_official_label_in_dataset_tools():
    assert "unsupported" in build_real.LABELS and "unsupported" in label_report.LABELS and "unsupported" in logchunks.RULES_RE
    rx = logchunks.RULES_RE["unsupported"]
    assert rx.search("The version '3.8' with architecture 'x64' was not found for Ubuntu 26.04.")
    assert rx.search("Error: Found invalid or discontinued Node.js Version")
    assert not rx.search("npm ERR! code ERESOLVE")
