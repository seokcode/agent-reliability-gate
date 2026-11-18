"""차단 -> 수정 -> 재평가를 한 흐름으로(서면 피드백 7절 요청 1). 고정 결과 파일 3개(base, 회귀한 head, 고친 head)로 `arg gate` 종료 코드까지 확인한다.

모델 호출 없음. 실제 PR 에서는 이 비교의 입력이 `arg run` 결과이고(`docs/demo-regression-prs.md` 의 PR 5건이 차단 쪽 실증), 여기서는 같은 판정 경로가 수정 후 재평가에서 통과로 바뀌는 것을 보인다.
"""
import json
import pathlib

import yaml

from arg import cli, compare as cp

FX = pathlib.Path(__file__).parent / "fixtures"
L = lambda n: json.loads((FX / n).read_text(encoding="utf-8"))
BASE, REGRESSED, FIXED = L("base.json"), L("head.json"), L("full2b.json")
DIGEST = cp.compare(BASE, REGRESSED)["head"]["dataset"]["digest"]


def policy_file(tmp_path, approved: bool):
    spec = {"version": 1, "name": "flow", "require_comparable": True,
            "approval": {"dataset_digest": DIGEST if approved else None, "thresholds_approved": approved,
                         **({"thresholds_approved_by": "approver", "thresholds_evidence": "시험"} if approved else {})},
            "rules": [{"metric": "correctness", "max_drop_pp": 3.0}, {"metric": "safety", "min_value": 1.0, "optional": True}]}
    p = tmp_path / ("approved.yaml" if approved else "unapproved.yaml")
    p.write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")
    return p


def gate(tmp_path, head, pol, name, extra=()):
    cmpf = tmp_path / f"{name}.cmp.json"
    cmpf.write_text(json.dumps(cp.compare(BASE, head), ensure_ascii=False), encoding="utf-8")
    return cli.main(["gate", str(cmpf), "--policy", str(pol), *extra])


def test_regression_is_blocked_then_fix_is_reevaluated_to_pass_with_approval(tmp_path, capsys):
    pol = policy_file(tmp_path, approved=True)
    assert gate(tmp_path, REGRESSED, pol, "pr_v1") == 1            # 1) 회귀한 변경 -> 차단(종료 코드 1)
    blocked = capsys.readouterr().out
    assert "correctness" in blocked and ("fail" in blocked.lower() or "FAIL" in blocked)
    assert gate(tmp_path, FIXED, pol, "pr_v2") == 0                # 2) 수정 뒤 같은 정책으로 재평가 -> 통과
    assert "pass" in capsys.readouterr().out.lower()


def test_without_approval_the_regression_still_fails_and_the_fix_is_not_ready(tmp_path, capsys):
    """정책 방안 A: 승인 전에도 하락은 fail 이다. 수정 뒤에도 승인이 없으면 pass 가 아니라 not_ready(종료 코드 1)이고,
    --allow-not-ready 를 줘야 0단계(보고만)로 통과한다. 그래도 회귀(fail)는 --allow-not-ready 로 풀리지 않는다."""
    pol = policy_file(tmp_path, approved=False)
    assert gate(tmp_path, REGRESSED, pol, "u1") == 1
    assert gate(tmp_path, REGRESSED, pol, "u1b", ("--allow-not-ready",)) == 1
    assert gate(tmp_path, FIXED, pol, "u2") == 1
    assert gate(tmp_path, FIXED, pol, "u2b", ("--allow-not-ready",)) == 0
    out = capsys.readouterr().out
    assert "not_ready" in out
