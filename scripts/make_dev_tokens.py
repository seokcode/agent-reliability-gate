"""로컬 시연용 API 토큰을 만든다. 서버 파일(secrets/tokens.json)에는 sha256 해시만, 평문은 secrets/tokens.env 에만 둔다(둘 다 git 제외).
멤버 subject: root(platform_admin), alice(evaluator), carol(approver), bob(viewer). 이미 있으면 덮어쓰지 않는다."""
import hashlib
import json
import pathlib
import secrets

OUT = pathlib.Path(__file__).parent / "secrets"  # scripts/secrets/ 는 gitignore
USERS = {"admin": ("root", True), "eval": ("alice", False), "approver": ("carol", False), "viewer": ("bob", False)}

if (OUT / "tokens.json").exists():
    raise SystemExit("secrets/tokens.json 이 이미 있다. 새로 만들려면 secrets/ 를 지우고 다시 실행하라.")
OUT.mkdir(exist_ok=True)
table, env = {}, []
for key, (sub, pa) in USERS.items():
    t = "arg-" + secrets.token_urlsafe(24)
    table[hashlib.sha256(t.encode()).hexdigest()] = {"subject": sub, "platform_admin": pa}
    env.append(f"ARG_E2E_TOKEN_{key.upper()}={t}")
(OUT / "tokens.json").write_text(json.dumps(table, indent=2), encoding="utf-8")
(OUT / "tokens.env").write_text("\n".join(env) + "\n", encoding="utf-8")
print("secrets/tokens.json, secrets/tokens.env 생성(값은 출력하지 않음)")
