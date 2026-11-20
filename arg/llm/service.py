"""제공사·역할 서비스. 네트워크는 `arg/netguard.py`(SSRF 방어)로만 나가고, 키는 `arg/secretbox.py` 로 암호화해 저장한다.

비밀 취급: 키 평문은 (1) 요청 본문으로 들어와 암호화되는 순간, (2) 연결 테스트 때 복호화되어 제공사로 보내지는 순간에만 메모리에 있다. 응답·로그·감사 기록에는
암호문도 평문도 넣지 않고 지문(`key_fingerprint`)과 설정 여부만 낸다.
"""
from __future__ import annotations

import datetime as dt
import fnmatch
import json
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import netguard, secretbox
from ..db.models import LlmModelRole, LlmProvider
from . import kinds

ROLES = ("cross_judge", "main_judge", "default_agent")
MAX_PATTERNS = 50


class LlmError(ValueError):
    """사용자에게 그대로 보여 줄 수 있는 한국어 오류."""


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def public(p: LlmProvider) -> dict:
    """API 응답용. 키는 설정 여부와 지문만."""
    return {"id": str(p.id), "name": p.name, "kind": p.kind, "base_url": p.base_url, "enabled": p.enabled, "key_set": True,
            "key_fingerprint": p.key_fingerprint, "allow_patterns": p.allow_patterns or [], "deny_patterns": p.deny_patterns or [],
            "models": list(p.models_cache or []), "last_test_status": p.last_test_status, "last_test_error": p.last_test_error,
            "last_test_at": p.last_test_at.isoformat() if p.last_test_at else None,
            "external_transfer_notice": "이 제공사를 켜면 평가 프롬프트와 응답이 해당 제공사로 전송됩니다."}


def _patterns(v, name: str) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > MAX_PATTERNS or not all(isinstance(x, str) and 0 < len(x) <= 100 for x in v):
        raise LlmError(f"{name} 는 문자열 목록(최대 {MAX_PATTERNS}개, 각 100자 이하)이어야 한다")
    return v


def _base_url(kind: kinds.Kind, base_url: str | None, allow_private=(), resolver=None) -> str:
    url = (base_url or kind.default_base_url or "").strip().rstrip("/")
    if not url:
        raise LlmError("이 종류는 base URL 이 필요하다")
    try:
        netguard.validate_url(url, kind.allow_hosts, allow_private, **({"resolver": resolver} if resolver else {}))
    except netguard.UnsafeUrl as e:
        raise LlmError(f"base URL 을 쓸 수 없다: {e}") from None
    return url


def create_provider(db: Session, actor: str, *, name: str, kind: str, api_key: str, base_url: str | None = None, enabled: bool = True,
                    allow_patterns=None, deny_patterns=None, allow_private=(), resolver=None) -> LlmProvider:
    if not name or len(name) > 80:
        raise LlmError("이름은 1~80자여야 한다")
    k = _kind(kind)
    if not api_key or not api_key.strip():
        raise LlmError("API 키가 필요하다")
    if db.scalar(select(LlmProvider.id).where(LlmProvider.name == name)) is not None:
        raise LlmError("같은 이름의 제공사가 이미 있다")
    url = _base_url(k, base_url, allow_private, resolver)
    try:
        ct = secretbox.encrypt(api_key.strip())
    except secretbox.SecretBoxError as e:
        raise LlmError(str(e)) from None
    p = LlmProvider(name=name, kind=kind, base_url=url, secret_ciphertext=ct, key_fingerprint=secretbox.fingerprint(api_key.strip()),
                    enabled=enabled, allow_patterns=_patterns(allow_patterns, "allow_patterns"), deny_patterns=_patterns(deny_patterns, "deny_patterns"),
                    created_by=actor)
    db.add(p)
    db.flush()
    return p


def _kind(kind: str) -> kinds.Kind:
    try:
        return kinds.get(kind)
    except ValueError as e:
        raise LlmError(str(e)) from None


def update_provider(db: Session, p: LlmProvider, *, name=None, base_url=None, api_key=None, enabled=None, allow_patterns=None,
                    deny_patterns=None, allow_private=(), resolver=None) -> dict:
    """바뀐 항목 이름 목록을 돌려준다(감사용, 키 값 제외). 키를 바꾸면 모델 캐시와 마지막 테스트 결과를 비운다."""
    changed: list[str] = []
    if name is not None and name != p.name:
        if not name or len(name) > 80:
            raise LlmError("이름은 1~80자여야 한다")
        if db.scalar(select(LlmProvider.id).where(LlmProvider.name == name, LlmProvider.id != p.id)) is not None:
            raise LlmError("같은 이름의 제공사가 이미 있다")
        p.name = name
        changed.append("name")
    if base_url is not None and base_url.strip().rstrip("/") != (p.base_url or ""):
        p.base_url = _base_url(_kind(p.kind), base_url, allow_private, resolver)
        changed.append("base_url")
    if api_key is not None:
        if not api_key.strip():
            raise LlmError("API 키가 비어 있다")
        try:
            p.secret_ciphertext = secretbox.encrypt(api_key.strip())
        except secretbox.SecretBoxError as e:
            raise LlmError(str(e)) from None
        p.key_fingerprint = secretbox.fingerprint(api_key.strip())
        changed.append("api_key")
    if enabled is not None and enabled != p.enabled:
        p.enabled = enabled
        changed.append("enabled")
    if allow_patterns is not None:
        p.allow_patterns = _patterns(allow_patterns, "allow_patterns")
        changed.append("allow_patterns")
    if deny_patterns is not None:
        p.deny_patterns = _patterns(deny_patterns, "deny_patterns")
        changed.append("deny_patterns")
    if {"api_key", "base_url"} & set(changed):
        p.models_cache, p.last_test_status, p.last_test_error, p.last_test_at = None, None, None, None
    db.flush()
    return {"changed": changed}


def filter_models(ids: list[str], allow: list[str], deny: list[str]) -> list[str]:
    out = []
    for m in ids:
        if allow and not any(fnmatch.fnmatchcase(m, a) for a in allow):
            continue
        if any(fnmatch.fnmatchcase(m, d) for d in deny):
            continue
        out.append(m)
    return sorted(set(out))


def parse_model_ids(body: bytes) -> list[str]:
    try:
        d = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        raise LlmError("제공사 응답이 JSON 이 아니다") from None
    rows = d.get("data") if isinstance(d, dict) else None
    if not isinstance(rows, list):
        raise LlmError("제공사 응답에 모델 목록(data)이 없다")
    return [r["id"] for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)]


def test_provider(db: Session, p: LlmProvider, *, allow_private=(), resolver=None, opener=None, timeout: float = 10.0) -> dict:
    """연결 테스트: 제공사의 모델 목록을 조회한다. 결과(성공·실패 사유)를 저장하고 그대로 돌려준다. 키·응답 본문 원문은 저장·반환하지 않는다."""
    k = _kind(p.kind)
    try:
        key = secretbox.decrypt(p.secret_ciphertext)
        url = _base_url(k, p.base_url, allow_private, resolver) + k.models_path
        kw = {"allow_hosts": k.allow_hosts, "allow_private": allow_private, "timeout": timeout}
        if resolver:
            kw["resolver"] = resolver
        if opener:
            kw["opener"] = opener
        status, _, body = netguard.safe_request("GET", url, k.headers(key), **kw)
        if status in (401, 403):
            raise LlmError(f"인증이 거부됐다(HTTP {status}): 키를 확인한다")
        if status != 200:
            raise LlmError(f"모델 목록 조회가 실패했다(HTTP {status})")
        models = filter_models(parse_model_ids(body), p.allow_patterns or [], p.deny_patterns or [])
        p.models_cache, p.last_test_status, p.last_test_error = models, "ok", None
        result = {"ok": True, "status": status, "models": models, "error": None}
    except (LlmError, secretbox.SecretBoxError, netguard.UnsafeUrl) as e:
        msg = str(e)[:300]
        p.last_test_status, p.last_test_error = "error", msg
        result = {"ok": False, "status": None, "models": list(p.models_cache or []), "error": msg}
    p.last_test_at = _now()
    db.flush()
    return result


def all_models(db: Session) -> list[dict]:
    """켜진 제공사의 캐시된 모델(마지막 연결 테스트 기준)을 합친다."""
    out = []
    for p in db.scalars(select(LlmProvider).where(LlmProvider.enabled.is_(True)).order_by(LlmProvider.name)):
        for m in p.models_cache or []:
            out.append({"model_id": m, "provider_id": str(p.id), "provider": p.name, "kind": p.kind})
    return out


def _provider_of_model(db: Session, model_id: str) -> LlmProvider | None:
    for p in db.scalars(select(LlmProvider).where(LlmProvider.enabled.is_(True)).order_by(LlmProvider.name)):
        if model_id in (p.models_cache or []):
            return p
    return None


def set_role(db: Session, actor: str, role: str, model_id: str) -> dict:
    """용도에 모델을 지정한다. 켜진 제공사의 조회된 모델이어야 한다(오타 방지). 반환: {role, model_id, provider, warnings}."""
    if role not in ROLES:
        raise LlmError(f"알 수 없는 용도: {role} (가능: {', '.join(ROLES)})")
    p = _provider_of_model(db, model_id)
    if p is None:
        raise LlmError("켜진 제공사의 조회된 모델 목록에 없는 모델이다. 제공사를 연결 테스트해 목록을 갱신한 뒤 고른다")
    warnings: list[str] = []
    other = db.scalar(select(LlmModelRole).where(LlmModelRole.role == ("main_judge" if role == "cross_judge" else "cross_judge")))
    if role in ("cross_judge", "main_judge") and other is not None and other.provider_id == p.id:
        warnings.append("메인 판정과 교차 판정이 같은 제공사라 독립성이 약하다(다른 계열 권장)")
    r = db.scalar(select(LlmModelRole).where(LlmModelRole.role == role))
    if r is None:
        r = LlmModelRole(role=role, model_id=model_id, provider_id=p.id, updated_by=actor)
        db.add(r)
    else:
        r.model_id, r.provider_id, r.updated_by = model_id, p.id, actor
    db.flush()
    return {"role": role, "model_id": model_id, "provider": p.name, "warnings": warnings}


def clear_role(db: Session, role: str) -> bool:
    r = db.scalar(select(LlmModelRole).where(LlmModelRole.role == role))
    if r is None:
        return False
    db.delete(r)
    db.flush()
    return True


def roles(db: Session) -> dict:
    out = {r: None for r in ROLES}
    for r in db.scalars(select(LlmModelRole)):
        p = db.get(LlmProvider, r.provider_id) if r.provider_id else None
        out[r.role] = {"model_id": r.model_id, "provider": p.name if p else None, "updated_by": r.updated_by}
    return out


def effective_role(db: Session, role: str) -> str | None:
    """실행을 시작할 때 쓸 모델: 지정돼 있고 그 제공사가 켜져 있을 때만. 아니면 None(기존 Helm 값으로 되돌아간다)."""
    r = db.scalar(select(LlmModelRole).where(LlmModelRole.role == role))
    if r is None or r.provider_id is None:
        return None
    p = db.get(LlmProvider, r.provider_id)
    return r.model_id if (p is not None and p.enabled) else None


def delete_provider(db: Session, p: LlmProvider) -> list[str]:
    """제공사를 지운다. 이 제공사의 모델을 쓰던 용도 지정은 함께 해제된다(해제된 용도 목록을 돌려준다)."""
    cleared = [r.role for r in db.scalars(select(LlmModelRole).where(LlmModelRole.provider_id == p.id))]
    for r in db.scalars(select(LlmModelRole).where(LlmModelRole.provider_id == p.id)):
        db.delete(r)
    db.delete(p)
    db.flush()
    return cleared


def new_id() -> str:
    return str(uuid.uuid4())
