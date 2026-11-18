"""GitHub App 웹훅 수신(`POST /github/webhook`). 인증은 사용자 토큰이 아니라 **웹훅 서명**(X-Hub-Signature-256)이다.

서명이 틀리면 401 로 거부하고 아무것도 처리하지 않는다. 같은 X-GitHub-Delivery 는 한 번만 처리한다.
비밀값(`ARG_GITHUB_WEBHOOK_SECRET`)·App id(`ARG_GITHUB_APP_ID`)·비공개 키는 환경 변수로만 받는다.
테스트나 다른 구성에서는 `app.state.github_handler_factory(db)` 로 처리기를 바꿔 끼울 수 있다.

한계: 처리를 요청 안에서 동기로 한다. 분류에 모델 호출이 들어 GitHub 의 응답 제한 시간(10초)을 넘기면 GitHub 가 실패로 표시하고 재전송할 수 있다.
같은 전달은 처리 기록(`github_deliveries`)과 실패 job 의 (run, job) 고유 제약으로 중복 처리되지 않게 했다.
"""
from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from ..github_app import auth as _auth
from ..github_app import webhook as _wh
from ..github_app.client import GitHubClient
from ..github_app.handler import AppSettings, Handler
from ..github_app.store import SqlStore

router = APIRouter(prefix="/github", tags=["github-app"])


def _default_handler(db) -> Handler:
    from .. import common as ac
    app_id = os.environ.get("ARG_GITHUB_APP_ID")
    pem = _auth.load_private_key()
    if not app_id or not pem:
        raise HTTPException(503, "GitHub App 설정이 없다(ARG_GITHUB_APP_ID, ARG_GITHUB_APP_PRIVATE_KEY[_FILE])")
    client = GitHubClient()
    tokens = _auth.TokenProvider(app_id, _auth.rs256_signer(pem), client.http)

    def llm(model, prompt):
        return ac.call_llm(model, prompt, temperature=0.0, max_tokens=300)["text"]
    return Handler(SqlStore(db), tokens, client, llm, AppSettings.from_env())


@router.post("/webhook")
async def webhook(request: Request):
    body = await request.body()
    try:
        delivery = _wh.parse(request.headers, body, os.environ.get("ARG_GITHUB_WEBHOOK_SECRET"))
    except _wh.WebhookError as e:
        raise HTTPException(e.status, e.message) from None
    factory = getattr(request.app.state, "github_handler_factory", None)
    db = request.app.state.session_factory()
    try:
        handler = factory(db) if factory else _default_handler(db)
        out = await run_in_threadpool(handler.handle, delivery)
        db.commit()
        return out
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
