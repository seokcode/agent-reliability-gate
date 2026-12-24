"""시험이 만든 앱이 프로세스에 쌓이지 않는지 본다. 쌓이면 CI 러너가 노드 메모리를 다 써 운영 파드가 재시작한다(#501)."""
import gc
import weakref

import pytest

_apps: list = []


@pytest.mark.parametrize("n", [1, 2, 3])
def test_finished_apps_are_released(api, n):
    gc.collect()
    assert [r for r in _apps if r() is not None] == []          # 앞 시험의 앱은 이미 놓였어야 한다
    _apps.append(weakref.ref(api.app))
