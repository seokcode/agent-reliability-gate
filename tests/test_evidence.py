from arg import evidence as ev

LOG = "line a\n##[error]Label check failed: required 1 prefixed with 'kind/', but found 0.\n##[error]Process completed with exit code 1."


def test_presence_and_informative():
    good = 'other\nEvidence: "Label check failed: required 1 prefixed with \'kind/\', but found 0."'
    assert ev.presence(good, LOG)[0] == 1.0 and ev.informative(good) == 1.0 and ev.rule_score(good, LOG) == 1.0
    fake = 'other\nEvidence: "disk quota exceeded while writing cache"'
    assert ev.presence(fake, LOG)[0] == 0.0 and ev.rule_score(fake, LOG) == 0.0
    generic = 'other\nEvidence: "##[error]Process completed with exit code 1."'
    assert ev.presence(generic, LOG)[0] == 1.0 and ev.informative(generic) == 0.0   # 있어도 원인이 아니다
    assert ev.rule_score("other", LOG) is None                                         # 인용이 없으면 측정 불가


def test_combine_uses_weights_and_handles_missing():
    w = {"w_rule": 0.7, "w_judge": 0.3, "weak_threshold": 0.3}
    assert round(ev.combine(1.0, 0.0, w), 2) == 0.7
    assert ev.combine(None, 0.5, w) == 0.5 and round(ev.combine(0.4, None, w), 6) == 0.4 and ev.combine(None, None, w) is None
    assert ev.is_weak(0.2, w) and not ev.is_weak(0.9, w)
