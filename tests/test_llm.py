"""后台模型调用（llm.py）：走中转站、记用量、按任务选模型。"""
import asyncio
import dataclasses
import sqlite3

import httpx
import pytest

from weimian_memory import usage
from weimian_memory.llm import FakeLLM, GatewayLLM, LLMError, for_task
from weimian_memory.models import Model

CLAUDE = Model("claude-a", "anthropic", "https://relay.example/v1", "claude-real", "sk-relaykey123456",
               prompt_cache="explicit")


def test_gateway_llm_calls_relay_and_records_usage(tmp_path):
    db = tmp_path / "m.sqlite3"
    usage.init(db)
    seen = []

    def reply(request):
        seen.append(request)
        if len(seen) == 2:
            return httpx.Response(500, json={"error": "boom sk-relaykey123456"})
        return httpx.Response(200, json={"id": "m", "stop_reason": "end_turn", "content": [{"type": "text", "text": "好"}],
                                         "usage": {"input_tokens": 10, "output_tokens": 2}})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            llm = GatewayLLM(db, CLAUDE, client)
            got = await llm.complete("memory_organize", "规则", "原话", max_tokens=100)
            assert got.text == "好" and got.usage["input"] == 10
            with pytest.raises(LLMError) as err:
                await llm.complete("memory_organize", "规则", "原话")
            assert "sk-relaykey" not in str(err.value)
    asyncio.run(go())
    rows = sqlite3.connect(db).execute("SELECT purpose, status FROM model_calls ORDER BY rowid").fetchall()
    assert rows == [("memory_organize", 200), ("memory_organize", 502)]
    assert b'"system"' in seen[0].content and b"claude-real" in seen[0].content
    assert b"cache_control" not in seen[0].content                 # 后台调用不写提示缓存


def test_for_task_and_fake():
    models = {"claude-a": CLAUDE}
    assert for_task("organize", "db", models, {"WEIMIAN_MODEL_BACKGROUND": "claude-a"}).model == "claude-a"
    assert for_task("organize", "db", models, {"WEIMIAN_MODEL_ORGANIZE": "nope"}) is None
    assert for_task("portrait", "db", models, {}) is None
    fake = FakeLLM("一", lambda s, u: u.upper(), LLMError("x"))
    assert asyncio.run(fake.complete("p", "s", "u")).text == "一"
    assert asyncio.run(fake.complete("p", "s", "ab")).text == "AB"
    with pytest.raises(LLMError):
        asyncio.run(fake.complete("p", "s", "u"))


def _resp(code):
    return lambda: httpx.Response(code, json={"error": "limit"})


def _ok():
    return httpx.Response(200, json={"id": "m", "stop_reason": "end_turn", "content": [{"type": "text", "text": "好"}],
                                     "usage": {"input_tokens": 10, "output_tokens": 2}})


def _gateway(tmp_path, replies, **kwargs):
    """replies 是一串「返回响应的函数」，按顺序给每次请求；返回 (库, 记下的等待秒数, 跑一次 complete 的函数)。"""
    db = tmp_path / "m.sqlite3"
    usage.init(db)
    waited, left = [], list(replies)

    async def no_sleep(seconds):
        waited.append(seconds)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: left.pop(0)())) as client:
            llm = GatewayLLM(db, CLAUDE, client, sleep=no_sleep, **kwargs)
            return await llm.complete("memory_organize", "规则", "原话")
    return db, waited, go


def _statuses(db):
    return [s for (s,) in sqlite3.connect(db).execute("SELECT status FROM model_calls ORDER BY rowid")]


def test_gateway_llm_waits_and_retries_on_429(tmp_path):
    db, waited, go = _gateway(tmp_path, [_resp(429), _resp(429), _ok])
    assert asyncio.run(go()).text == "好"
    assert waited == [15, 30]
    assert _statuses(db) == [429, 429, 200]            # 每次实际请求各记一条


def test_gateway_llm_gives_up_after_all_429_waits(tmp_path):
    db, waited, go = _gateway(tmp_path, [_resp(429)] * 4)
    with pytest.raises(LLMError) as err:
        asyncio.run(go())
    assert "429" in str(err.value)
    assert waited == [15, 30, 60]
    assert _statuses(db) == [429, 429, 429, 429]


def test_gateway_llm_does_not_wait_for_other_errors(tmp_path):
    db, waited, go = _gateway(tmp_path, [_resp(500)])
    with pytest.raises(LLMError):
        asyncio.run(go())
    assert waited == [] and _statuses(db) == [502]


def test_gateway_llm_empty_waits_means_no_retry(tmp_path):
    db, waited, go = _gateway(tmp_path, [_resp(429)], waits=())
    with pytest.raises(LLMError):
        asyncio.run(go())
    assert waited == [] and _statuses(db) == [429]


def test_fallback_llm_switches_only_when_primary_fails():
    from weimian_memory.llm import FallbackLLM
    main, spare = FakeLLM("主"), FakeLLM("备")
    both = FallbackLLM(main, spare)
    assert asyncio.run(both.complete("p", "s", "u")).text == "主" and spare.calls == []
    assert asyncio.run(both.complete("p", "s", "u")).text == "备"          # 主的没回复了（LLMError）→ 备用
    with pytest.raises(LLMError):
        asyncio.run(both.complete("p", "s", "u"))                          # 都失败：报错


def test_for_task_wraps_fallback_only_when_configured(tmp_path):
    from weimian_memory.llm import FallbackLLM
    other = dataclasses.replace(CLAUDE, name="spare")
    models = {CLAUDE.name: CLAUDE, "spare": other}
    env = {"WEIMIAN_MODEL_BACKGROUND": CLAUDE.name}
    assert isinstance(for_task("organize", tmp_path / "m.sqlite3", models, env), GatewayLLM)
    got = for_task("organize", tmp_path / "m.sqlite3", models, {**env, "WEIMIAN_MODEL_BACKGROUND_FALLBACK": "spare"})
    assert isinstance(got, FallbackLLM) and got.model == CLAUDE.name and got.backup.model == "spare"
    same = for_task("organize", tmp_path / "m.sqlite3", models, {**env, "WEIMIAN_MODEL_BACKGROUND_FALLBACK": CLAUDE.name})
    assert isinstance(same, GatewayLLM)
