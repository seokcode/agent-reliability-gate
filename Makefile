# 릴리스 게이트: 이미지 게시(.github/workflows/publish-images.yml) 전에 반드시 통과해야 하는 검사.
# 한계: 승인된 ARG 데이터셋·threshold 가 아직 없어 "품질 승인"은 포함하지 않는다. 지금의 게이트는 시험·빌드·차트 검사와
# 합성 fixture 에 대한 `arg gate` 보고(승인 전이라 --allow-not-ready)다. 승인 후에는 --allow-not-ready 를 빼서 not_ready/fail 을 차단으로 바꾼다.
PY ?= python

.PHONY: release-gate test frontend chart gate-report

release-gate: test frontend chart gate-report

test:
	PYTHONUTF8=1 $(PY) -m pytest -q -p no:cacheprovider

frontend:
	cd frontend && npm ci --no-audit --no-fund && npm test && npm run build

chart:
	helm lint deploy/helm/arg --set image.api.digest=sha256:$(shell $(PY) -c "print('a'*64)") --set image.web.digest=sha256:$(shell $(PY) -c "print('b'*64)") --set image.eval.digest=sha256:$(shell $(PY) -c "print('c'*64)")

gate-report:
	$(PY) -m arg.cli compare ci/fixtures/base.json ci/fixtures/head.json --out-dir out --name cmp
	# ci/fixtures/head.json carries a planted regression (correctness -6.9%p). Since 2026-11-18 drops are enforced before approval,
	# so the gate must answer fail here. The step passes only when it does: it checks the gate, not the fixture.
	$(PY) -m arg.cli gate out/cmp.json --policy policies/default.yaml --allow-not-ready --out out/gate.json || true
	$(PY) -c "import json,sys; g=json.load(open('out/gate.json')); ok=g['decision']=='fail' and any(r['rule']=='metric.correctness' for r in g['reasons']); print('gate-report:', g['decision'], 'expected fail on metric.correctness'); sys.exit(0 if ok else 1)"
