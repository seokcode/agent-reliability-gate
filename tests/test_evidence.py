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


def test_rule_score_reads_classify_p1_json_answers():
    # #248: classify-p1 answers in one JSON line; the rule score used to be missing for every such run.
    from arg import evidence as ev
    log = "Run npm ci\nnpm ERR! code ERESOLVE could not resolve dependency tree\nexit 1"
    out = '{"label": "dependency_conflict", "evidence": "npm ERR! code ERESOLVE could not resolve dependency tree", "confidence": 0.9}'
    assert ev.presence(out, log)[0] == 1.0
    assert ev.rule_score(out, log) is not None
    fenced = "```json\n" + out + "\n```"
    assert ev.presence(fenced, log)[0] == 1.0
    assert ev.presence('{"label": "other", "evidence": "not in the log at all, invented"}', log)[0] == 0.0


def test_legacy_answers_are_read_exactly_as_before():
    from arg import evidence as ev
    out = 'other\nEvidence: "Error: boom happened here"'
    assert ev.quotes(out) == ["error: boom happened here"]
    # JSON on the evidence line of a two-line answer is quoted text, not rewritten
    js = 'other\nEvidence: "{\"evidence\": \"x\", \"a\": 1} parse failed"'
    assert ev._json_answer_as_text(js) == js
    assert ev.quotes(js) == ev.quotes(js)                  # deterministic
    assert ev.quotes(js) and all("parse failed" in q or "evidence" in q for q in ev.quotes(js))


def test_broken_or_keyless_json_answers_fall_back_to_the_old_reading():
    from arg import evidence as ev
    broken = '{"label": "other", "evidence": "unterminated'
    keyless = '{"label": "other", "confidence": 0.5}'
    assert ev._json_answer_as_text(broken) == broken and ev._json_answer_as_text(keyless) == keyless
    assert ev.quotes(broken) == [] and ev.quotes(keyless) == []          # one line: no quotes, as before the change
