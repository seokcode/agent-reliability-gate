"""ARG 를 내 컴퓨터에서 한 번에 띄워 보고 자동 점검을 돌리는 도우미. 필요한 것: Docker 와 Python 3(추가 설치 없음).

  python scripts/try_it.py          # 빌드 → 실행 → 자동 점검(38단계) → 브라우저 주소 안내 (처음에는 5~10분 걸린다)
  python scripts/try_it.py --down   # 만든 컨테이너·네트워크·임시 파일을 모두 지운다

쿠버네티스 배포가 아니라 "한 대의 PC 에서 ARG 가 동작하는지 보는" 체험용이다(배포 기준은 Kubernetes 이며 Docker Compose 는 쓰지 않는다).
비밀값: DB 비밀번호·API 토큰·관리자 비밀번호는 이 실행에서 새로 만든 임시 값이다. 토큰은 .try_it/ 폴더(git 제외)에 두고, 관리자 비밀번호는 끝에 화면에 한 번 보여 준다. 외부로 보내지 않는다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE = ROOT / ".try_it"
NET, DB, API, WEB = "arg-tryit", "arg-tryit-db", "arg-tryit-api", "arg-tryit-web"
API_PORT, WEB_PORT = 18000, 18080
USERS = {"ADMIN": ("root", True), "EVAL": ("alice", False), "APPROVER": ("carol", False), "VIEWER": ("bob", False)}


def sh(*cmd: str, check: bool = True, quiet: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(list(cmd), check=check, capture_output=quiet, text=True, encoding="utf-8")


def say(msg: str) -> None:
    print(f"\n▶ {msg}", flush=True)


def down() -> None:
    for c in (WEB, API, DB):
        sh("docker", "rm", "-f", c, check=False, quiet=True)
    sh("docker", "network", "rm", NET, check=False, quiet=True)
    shutil.rmtree(STATE, ignore_errors=True)
    print("정리했습니다(컨테이너 3개, 네트워크, .try_it 폴더). 만들어 둔 이미지(arg-api:tryit, arg-web:tryit)는 남겨 두었습니다: docker rmi arg-api:tryit arg-web:tryit")


def wait_http(url: str, what: str, tries: int = 60) -> None:
    for _ in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(2)
    raise SystemExit(f"{what} 이(가) 준비되지 않았습니다. `docker logs {API}` 로 원인을 확인하세요.")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--down", action="store_true", help="만든 것을 모두 지운다")
    ap.add_argument("--keep", action="store_true", help="점검이 끝나도 실행 상태를 유지한다(기본값; 브라우저로 직접 보려면 필요)")
    a = ap.parse_args()
    if a.down:
        down()
        return 0
    if not shutil.which("docker") or sh("docker", "info", check=False, quiet=True).returncode != 0:
        print("Docker 가 실행 중이 아닙니다. Docker Desktop 을 켠 뒤(고래 아이콘이 안정될 때까지 기다린 뒤) 다시 실행하세요.", file=sys.stderr)
        return 2
    down()   # 이전 체험의 잔여물을 먼저 정리한다
    STATE.mkdir(exist_ok=True)

    print("""
┌─────────────────────────────────────────────────────────────┐
│  이것은 '체험(demo)'입니다 — 쿠버네티스 배포 검증이 아닙니다.  │
│  단일 PC 에서 컨테이너로 흐름만 보여 주며, 평가 결과는 미리     │
│  저장된 예시입니다(모델 호출 없음). 실제 배포는 docs/local.md  │
│  (로컬 Helm)·docs/cloud/ (클라우드)를 보세요.                  │
└─────────────────────────────────────────────────────────────┘""")

    say("1/6 로그인 토큰과 DB 비밀번호를 새로 만듭니다(이 PC 안에서만 사용)")
    pw = secrets.token_hex(12)
    table, env_lines = {}, []
    for key, (sub, pa) in USERS.items():
        tok = "arg-" + secrets.token_urlsafe(24)
        table[hashlib.sha256(tok.encode()).hexdigest()] = {"subject": sub, "platform_admin": pa}
        env_lines.append(f"ARG_E2E_TOKEN_{key}={tok}")
    (STATE / "tokens.json").write_text(json.dumps(table), encoding="utf-8")
    (STATE / "tokens.env").write_text("\n".join(env_lines) + "\n", encoding="utf-8")
    tokens = dict(line.split("=", 1) for line in env_lines)
    admin_pw = secrets.token_urlsafe(12)   # 웹 로그인용(로그인 화면은 아이디·비밀번호만 받는다, #113)

    say("2/6 이미지를 만듭니다(처음 한 번은 몇 분 걸립니다)")
    sh("docker", "build", "-q", "-f", "deploy/docker/Dockerfile", "--target", "api", "-t", "arg-api:tryit", str(ROOT))
    sh("docker", "build", "-q", "-f", "deploy/docker/Dockerfile.web", "-t", "arg-web:tryit", str(ROOT))

    say("3/6 데이터베이스(PostgreSQL 17)를 띄우고 테이블을 만듭니다")
    sh("docker", "network", "create", NET, quiet=True)
    sh("docker", "run", "-d", "--name", DB, "--network", NET, "-e", "POSTGRES_USER=arg", "-e", "POSTGRES_DB=arg", "-e", f"POSTGRES_PASSWORD={pw}", "postgres:17", quiet=True)
    for _ in range(40):
        if sh("docker", "exec", DB, "pg_isready", "-U", "arg", "-d", "arg", check=False, quiet=True).returncode == 0:
            break
        time.sleep(2)
    time.sleep(3)
    url = f"postgresql+psycopg://arg:{pw}@{DB}:5432/arg"
    sh("docker", "run", "--rm", "--network", NET, "-e", f"ARG_DATABASE_URL={url}", "arg-api:tryit", "alembic", "upgrade", "head", quiet=True)
    sh("docker", "run", "--rm", "--network", NET, "-e", f"ARG_DATABASE_URL={url}", "-e", f"ARG_ADMIN_PASSWORD={admin_pw}", "arg-api:tryit",
       "python", "-m", "arg.cli", "user", "create-admin", "--email", "admin", "--password-env", "ARG_ADMIN_PASSWORD", quiet=True)

    say("4/6 ARG API 와 웹 화면을 띄웁니다")
    tokens_path = (STATE / "tokens.json").resolve().as_posix()
    sh("docker", "run", "-d", "--name", API, "--network", NET, "--network-alias", "arg-api", "-p", f"127.0.0.1:{API_PORT}:8000",
       "-e", f"ARG_DATABASE_URL={url}", "-e", "ARG_API_TOKENS_FILE=/run/secrets/tokens.json", "-e", "ARG_INSECURE_COOKIES=1",   # http://127.0.0.1 체험 전용: HTTPS 가 아니어도 로그인 쿠키가 저장되게 한다
       "-v", f"{tokens_path}:/run/secrets/tokens.json:ro", "--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL", "arg-api:tryit", quiet=True)
    sh("docker", "run", "-d", "--name", WEB, "--network", NET, "-p", f"127.0.0.1:{WEB_PORT}:8080",
       "-v", f"{(ROOT / 'deploy/helm/arg/files').as_posix()}:/etc/nginx/arg-locations:ro", "arg-web:tryit", quiet=True)
    wait_http(f"http://127.0.0.1:{API_PORT}/readyz", "ARG API")
    wait_http(f"http://127.0.0.1:{WEB_PORT}/", "ARG 웹")

    say("5/6 자동 점검 38단계를 실행합니다(모델 호출 없음, 미리 저장된 결과로 흐름만 확인)")
    repo = ROOT.resolve().as_posix()
    cmd = ["docker", "run", "--rm", "--network", NET, "-v", f"{repo}:/repo:ro"]
    for k, v in tokens.items():
        cmd += ["-e", f"{k}={v}"]
    cmd += ["arg-api:tryit", "python", "/repo/scripts/e2e.py", "--api", f"http://{API}:8000"]
    rc = sh(*cmd, check=False).returncode

    say("6/6 결과")
    print(f"""
 자동 점검: {'모두 통과' if rc == 0 else '실패한 단계가 있습니다(위 FAIL 줄 확인)'}

 브라우저로 직접 보기:  http://127.0.0.1:{WEB_PORT}
   - 로그인: 아이디 admin / 비밀번호 {admin_pw}   (이 체험에서만 쓰는 임시 값, --down 하면 사라집니다)
   - 화면에서 '프로젝트 E2E 데모'의 비교, 실패(fail) 판정, 승인 탭을 볼 수 있습니다.
 API 문서:           http://127.0.0.1:{API_PORT}/docs
 끝내고 싶을 때:     python scripts/try_it.py --down

 ⚠ 이 체험은 K8s/Helm 배포, 실제 모델 품질, 로그인(OIDC)을 검증하지 않습니다.
   실제 배포: docs/local.md(로컬 Helm) · docs/cloud/(클라우드).
""")
    return 0 if rc == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
