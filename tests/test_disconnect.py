"""修复2：Home 断开时网关取消上游请求。"""
import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from weimian_memory import app as app_module
from weimian_memory.app import create_app
from weimian_memory.config import Settings
from weimian_memory.disconnect import ClientGone, run_unless_disconnected
from weimian_memory.models import Model

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CLAUDE = Model("claude-a", "anthropic", "https://relay.example/v1", "claude-real", "sk-relaykey123456")


class FakeRequest:
    """第 gone_after 次之后的 is_disconnected() 返回 True；None 表示一直连着。"""

    def __init__(self, gone_after=None):
        self.calls, self.gone_after = 0, gone_after

    async def is_disconnected(self):
        self.calls += 1
        return self.gone_after is not None and self.calls > self.gone_after


def _slow(state):
    async def slow():
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise
    return slow()


def test_result_when_upstream_finishes_first():
    async def work():
        await asyncio.sleep(0)
        return "ok"
    assert asyncio.run(run_unless_disconnected(FakeRequest(), work(), poll=0.01)) == "ok"


def test_disconnect_cancels_upstream():
    state = {}

    async def main():
        await run_unless_disconnected(FakeRequest(gone_after=1), _slow(state), poll=0.01)
    with pytest.raises(ClientGone):
        asyncio.run(main())
    assert state.get("cancelled") is True


def test_upstream_error_propagates():
    async def work():
        raise ValueError("上游坏了")
    with pytest.raises(ValueError):
        asyncio.run(run_unless_disconnected(FakeRequest(), work(), poll=0.01))


def test_handler_cancelled_also_cancels_upstream():
    state = {}

    async def main():
        outer = asyncio.ensure_future(run_unless_disconnected(FakeRequest(), _slow(state), poll=0.01))
        await asyncio.sleep(0.05)
        outer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await outer
        await asyncio.sleep(0.02)      # 让上游 task 收到取消
    asyncio.run(main())
    assert state.get("cancelled") is True


def test_endpoint_returns_499_when_home_gone(tmp_path, monkeypatch):
    async def gone(request, work, **kw):
        work.close()
        raise ClientGone()
    monkeypatch.setattr(app_module, "run_unless_disconnected", gone)
    never = httpx.MockTransport(lambda r: pytest.fail("不该真的请求上游"))
    app = create_app(Settings(api_token=TOKEN, data_dir=tmp_path, models_file=tmp_path / "none.json"),
                     models={"claude-a": CLAUDE}, transport=never)
    with TestClient(app) as client:
        r = client.post("/v1/chat/completions", headers=AUTH,
                        json={"model": "claude-a", "messages": [{"role": "user", "content": "在吗"}], "stream": False})
    assert r.status_code == 499
    assert "client_disconnected" in r.text
