"""공용 테스트 설정.

PostgreSQL 이 필요한 테스트(`requires_postgres`)는 ARG_TEST_DATABASE_URL 이 있을 때만 돈다. 없으면 건너뛰지만 그 skip 은
'통과'가 아니라 '미검증'이다(사유에 UNVERIFIED 표기). 릴리스·CI 에서는 ARG_REQUIRE_DB_TESTS=1 로 두어, URL 이 없으면
건너뛰지 않고 **실패**하게 한다.
"""
import os

import pytest


def pytest_configure(config):
    config.addinivalue_line("markers", "requires_postgres: 실제 PostgreSQL 이 필요한 테스트(ARG_TEST_DATABASE_URL)")


def pytest_collection_modifyitems(config, items):
    if os.environ.get("ARG_TEST_DATABASE_URL") or os.environ.get("ARG_REQUIRE_DB_TESTS") == "1":
        return    # URL 이 있으면 실행, 필수 모드면 아래 fixture 가 실패시킨다
    skip = pytest.mark.skip(reason="UNVERIFIED: ARG_TEST_DATABASE_URL 이 없어 PostgreSQL 테스트를 건너뜀 (통과 아님)")
    for item in items:
        if "requires_postgres" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def pg_url():
    url = os.environ.get("ARG_TEST_DATABASE_URL")
    if not url:
        pytest.fail("ARG_REQUIRE_DB_TESTS=1 인데 ARG_TEST_DATABASE_URL 이 없다 (PostgreSQL 테스트는 건너뛸 수 없다)")
    return url


@pytest.fixture(autouse=True)
def _preflight_off_by_default(monkeypatch):
    """모델 사전 검증(arg/preflight.py)은 실제 게이트웨이를 부른다. 기존 시험이 그 호출에 기대지 않게 기본은 끈다.
    사전 검증을 시험하는 파일은 가짜 call·listing 을 직접 넘긴다."""
    monkeypatch.setenv("ARG_PREFLIGHT", "off")
    from arg import preflight
    preflight.clear_cache()
