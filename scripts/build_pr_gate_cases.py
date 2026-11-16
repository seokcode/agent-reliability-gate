"""Build the PR-gate dataset (48 cases): the 24 reviewed cases of data/ci/ci_failure_cases.jsonl plus 24 new ones.

Why: with 24 cases one case is 4.2pp, larger than the 3pp rule, so run-to-run noise of one or two cases failed PRs
that did not change the agent (#300). 48 cases make one case 2.1pp. New cases are written by the agent (Kiro) in the
style of real GitHub Actions output, 3 per label, status provisional until a human reviews them.
"""
from __future__ import annotations

import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "ci" / "ci_failure_cases.jsonl"
OUT = ROOT / "data" / "ci" / "pr_gate_cases.jsonl"
E = "Error: Process completed with exit code 1."

NEW = [
    ("dependency_conflict", "[GitHub Actions] Run poetry install --no-root\nUpdating dependencies\nResolving dependencies...\n\nBecause pandas (2.2.3) depends on numpy (>=1.26.0)\n and myproject depends on numpy (<1.25), pandas is forbidden.\nSo, because myproject depends on pandas (2.2.3), version solving failed.\n" + E,
     "Relax the numpy upper bound or pin a pandas release that supports numpy<1.25."),
    ("dependency_conflict", "[GitHub Actions] Run go build ./...\ngo: github.com/acme/api imports\n\tgithub.com/acme/shared/v2@v2.4.0 requires go >= 1.23 (running go 1.22.5; GOTOOLCHAIN=local)\n" + E,
     "Upgrade the Go toolchain in setup-go to 1.23 or pin shared/v2 to a release that supports 1.22."),
    ("dependency_conflict", "[GitHub Actions] Run bundle install --jobs 4\nFetching gem metadata from https://rubygems.org/.........\nResolving dependencies...\nBundler could not find compatible versions for gem \"activesupport\":\n  In Gemfile:\n    rails (~> 7.1.0) was resolved to 7.1.3, which depends on\n      activesupport (= 7.1.3)\n    paper_trail (~> 15.0) was resolved to 15.1.0, which depends on\n      activesupport (>= 7.2)\n" + E,
     "Upgrade rails to 7.2 or pin paper_trail to a version compatible with activesupport 7.1."),
    ("compile_error", "[GitHub Actions] Run cargo build --release\n   Compiling ledger v0.3.1 (/home/runner/work/ledger)\nerror[E0308]: mismatched types\n  --> src/account.rs:58:20\n   |\n58 |     let balance: u64 = entry.amount;\n   |                  ---   ^^^^^^^^^^^^ expected `u64`, found `i64`\nerror: could not compile `ledger` (bin \"ledger\") due to 1 previous error\nError: Process completed with exit code 101.",
     "Convert the signed amount explicitly or change the balance type."),
    ("compile_error", "[GitHub Actions] Run ./gradlew compileJava\n> Task :app:compileJava FAILED\n/home/runner/work/shop/app/src/main/java/shop/OrderService.java:42: error: cannot find symbol\n        return repository.findByCustomer(customerId).stream().map(Order::toDto).toList();\n                         ^\n  symbol:   method findByCustomer(long)\n  location: variable repository of type OrderRepository\n1 error\nFAILURE: Build failed with an exception.\n" + E,
     "Add findByCustomer to OrderRepository or call the existing finder method."),
    ("compile_error", "[GitHub Actions] Run npx tsc -p tsconfig.json --noEmit\nsrc/routes/users.ts(27,15): error TS2339: Property 'emial' does not exist on type 'User'. Did you mean 'email'?\nsrc/routes/users.ts(31,9): error TS2554: Expected 2 arguments, but got 1.\nFound 2 errors in the same file, starting at: src/routes/users.ts:27\n" + E,
     "Fix the property name typo and pass the missing argument."),
    ("test_failure", "[GitHub Actions] Run go test ./...\n--- FAIL: TestParseDuration (0.00s)\n    duration_test.go:31: ParseDuration(\"90m\") = 1h0m0s, want 1h30m0s\nFAIL\nFAIL\tgithub.com/acme/timeutil\t0.012s\nok  \tgithub.com/acme/timeutil/clock\t0.009s\nFAIL\n" + E,
     "Fix minute handling in ParseDuration."),
    ("test_failure", "[GitHub Actions] Run npm test -- --ci\n FAIL  src/__tests__/price.test.js\n  ● formatPrice › rounds half up\n\n    expect(received).toBe(expected) // Object.is equality\n\n    Expected: \"10.05\"\n    Received: \"10.04\"\n\nTests:       1 failed, 57 passed, 58 total\n" + E,
     "Use decimal-safe rounding in formatPrice."),
    ("test_failure", "[GitHub Actions] Run mvn -B test\n[ERROR] Tests run: 12, Failures: 1, Errors: 0, Skipped: 0, Time elapsed: 0.84 s <<< FAILURE! -- in shop.InvoiceTest\n[ERROR] shop.InvoiceTest.taxIsAppliedOnce -- Time elapsed: 0.02 s <<< FAILURE!\norg.opentest4j.AssertionFailedError: expected: <110.00> but was: <121.00>\n[ERROR] BUILD FAILURE\n" + E,
     "Tax is applied twice; remove the second application."),
    ("image_pull_error", "[GitHub Actions] Run docker compose up -d db\n db Pulling\n db Error manifest for postgres:17.9-alpine3.99 not found: manifest unknown: manifest unknown\nError response from daemon: manifest for postgres:17.9-alpine3.99 not found: manifest unknown: manifest unknown\n" + E,
     "Use an existing postgres image tag."),
    ("image_pull_error", "[GitHub Actions] Initialize containers\n/usr/bin/docker pull ghcr.io/acme/builder:2026.11\n2026.11: Pulling from acme/builder\nno matching manifest for linux/amd64 in the manifest list entries\nWarning: Docker pull failed with exit code 1, back off 3.2 seconds before retry.\n/usr/bin/docker pull ghcr.io/acme/builder:2026.11\nno matching manifest for linux/amd64 in the manifest list entries\n##[error]Docker pull failed with exit code 1",
     "The image was published for arm64 only; build and push a linux/amd64 variant (multi-arch)."),
    ("image_pull_error", "[GitHub Actions] Run kubectl rollout status deploy/web -n staging --timeout=120s\nWaiting for deployment \"web\" rollout to finish: 0 of 1 updated replicas are available...\nweb-6f7c9d8b5-x2kqp   0/1   ErrImagePull   0   40s\n  Warning  Failed  kubelet  Failed to pull image \"registry.example.com/web:sha-1a2b3c\": rpc error: code = NotFound desc = failed to resolve reference: not found\nerror: timed out waiting for the condition\n" + E,
     "The image tag was not pushed; build and push sha-1a2b3c before deploying."),
    ("oom_killed", "[GitHub Actions] Run npm run build\n> next build\n   Creating an optimized production build ...\n<--- Last few GCs --->\n[2241:0x6f1c000]   112043 ms: Mark-Compact 2041.6 (2083.9) -> 2039.8 (2084.2) MB\nFATAL ERROR: Reached heap limit Allocation failed - JavaScript heap out of memory\nAborted (core dumped)\nError: Process completed with exit code 134.",
     "Raise --max-old-space-size or reduce build memory (split bundles)."),
    ("oom_killed", "[GitHub Actions] Run pytest -n 4 tests/integration\n[gw2] node down: Not properly terminated\nreplacing crashed worker gw2\nKilled\nkernel: Out of memory: Killed process 4120 (python) total-vm:9.8G, anon-rss:6.9G\nError: Process completed with exit code 137.",
     "Lower xdist workers or the dataset size; the integration fixtures exceed runner memory."),
    ("oom_killed", "[GitHub Actions] Run kubectl logs job/migrate -n ci\nmigrate-7t2ln   0/1   OOMKilled   0   2m\n    State:          Terminated\n      Reason:       OOMKilled\n      Exit Code:    137\n    Limits:\n      memory:  256Mi\nerror: job migrate failed\n" + E,
     "Increase the migrate job memory limit or batch the migration."),
    ("missing_secret_or_config", "[GitHub Actions] Run aws s3 sync dist/ s3://acme-web-staging --delete\nUnable to locate credentials. You can configure credentials by running \"aws configure\".\n" + E,
     "Configure AWS credentials (OIDC role or secrets) before the sync step."),
    ("missing_secret_or_config", "[GitHub Actions] Run npm publish --access public\nnpm error code ENEEDAUTH\nnpm error need auth This command requires you to be logged in to https://registry.npmjs.org/\nnpm error need auth You need to authorize this machine using `npm adduser`\n" + E,
     "Set NODE_AUTH_TOKEN from the NPM_TOKEN secret and configure the registry in setup-node."),
    ("missing_secret_or_config", "[GitHub Actions] Run python manage.py check --deploy\nTraceback (most recent call last):\n  File \"/home/runner/work/site/settings.py\", line 18, in <module>\n    SECRET_KEY = os.environ[\"DJANGO_SECRET_KEY\"]\n  File \"<frozen os>\", line 714, in __getitem__\nKeyError: 'DJANGO_SECRET_KEY'\n" + E,
     "Provide DJANGO_SECRET_KEY in the job environment."),
    ("network_timeout", "[GitHub Actions] Run pip install -r requirements.txt\nWARNING: Retrying (Retry(total=4, connect=None, read=None, redirect=None, status=None)) after connection broken by 'ReadTimeoutError(\"HTTPSConnectionPool(host='pypi.org', port=443): Read timed out. (read timeout=15)\")': /simple/requests/\nERROR: Could not find a version that satisfies the requirement requests==2.32.3 (from versions: none)\nERROR: No matching distribution found for requests==2.32.3\n" + E,
     "PyPI read timed out; retry, raise the timeout or use a package cache/mirror."),
    ("network_timeout", "[GitHub Actions] Run ./gradlew build\n> Could not resolve all files for configuration ':app:compileClasspath'.\n   > Could not resolve com.squareup.okhttp3:okhttp:4.12.0.\n      > Could not get resource 'https://repo.maven.apache.org/maven2/com/squareup/okhttp3/okhttp/4.12.0/okhttp-4.12.0.pom'.\n         > Connect to repo.maven.apache.org:443 [repo.maven.apache.org/151.101.40.209] failed: Connect timed out\n" + E,
     "Maven Central connect timed out; retry, enable the Gradle cache or a mirror."),
    ("network_timeout", "[GitHub Actions] Run helm repo add bitnami https://charts.bitnami.com/bitnami\nError: looks like \"https://charts.bitnami.com/bitnami\" is not a valid chart repository or cannot be reached: Get \"https://charts.bitnami.com/bitnami/index.yaml\": dial tcp 104.18.30.11:443: i/o timeout\n" + E,
     "The chart repository timed out; retry or vendor the chart."),
    ("permission_denied", "[GitHub Actions] Run gh release create v1.8.0 dist/*.tar.gz --generate-notes\nHTTP 403: Resource not accessible by integration (https://api.github.com/repos/acme/cli/releases)\n" + E,
     "Grant contents: write to the workflow token for release creation."),
    ("permission_denied", "[GitHub Actions] Run kubectl apply -f k8s/ -n production\nError from server (Forbidden): error when creating \"k8s/deploy.yaml\": deployments.apps is forbidden: User \"system:serviceaccount:ci:deployer\" cannot create resource \"deployments\" in API group \"apps\" in the namespace \"production\"\n" + E,
     "Bind a Role allowing deployments create/update in production to the ci:deployer service account."),
    ("permission_denied", "[GitHub Actions] Run gcloud run deploy api --image gcr.io/acme/api:sha-9f8e --region asia-northeast3\nERROR: (gcloud.run.deploy) PERMISSION_DENIED: Permission 'run.services.update' denied on resource 'namespaces/acme/services/api' (or resource may not exist).\n" + E,
     "Grant roles/run.developer to the CI service account."),
]


def rows():
    src = [json.loads(l) for l in SRC.read_text(encoding="utf-8").splitlines() if l.strip()]
    counts: dict[str, int] = {}
    for r in src:
        counts[r["expected_root_cause"]] = counts.get(r["expected_root_cause"], 0) + 1
    out = list(src)
    for label, evidence, fix in NEW:
        counts[label] += 1
        out.append({"id": f"{label}_{counts[label]:03d}", "category": label, "expected_root_cause": label, "evidence": evidence,
                    "reference_fix": fix, "ambiguous": False, "environment_sensitive": label in ("network_timeout", "oom_killed"),
                    "status": "provisional", "reviewed_by": "Kiro (AI, not a human review)", "reviewed_on": "2026-11-16",
                    "review_note": "#300 follow-up: written to grow the PR gate to 48 cases; human review pending"})
    return out


def main():
    data = rows()
    OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in data), encoding="utf-8")
    print(len(data), "->", OUT)


if __name__ == "__main__":
    main()
