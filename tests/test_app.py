import json
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from weimian_memory.app import create_app
from weimian_memory.config import Settings
from weimian_memory.models import Model
from weimian_memory import persona

TOKEN = "t" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CLAUDE = Model("claude-a", "anthropic", "https://relay.example/v1", "claude-real", "sk-relaykey123456",
               prompt_cache="explicit")
GPT = Model("gpt-b", "openai", "https://other.example/v1", "gpt-real", "sk-otherkey123456")


class Upstream:
    """假的中转站：记下收到的请求，按 reply 回。"""

    def __init__(self, reply):
        self.reply, self.requests = reply, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.reply(request) if callable(self.reply) else self.reply


class Recorder:
    def __init__(self, fail_after=False):
        self.calls, self.fail_after = [], fail_after

    async def before(self, ctx, messages):
        self.calls.append(("before", ctx.session))
        return [*messages, {"role": "user", "content": "[召回内容]"}]

    async def after(self, ctx, messages, reply):
        self.calls.append(("after", ctx.session, reply["content"]))
        if self.fail_after:
            raise RuntimeError("库锁住了")


def anthropic_ok(text="你好", usage=None):
    return httpx.Response(200, json={"id": "msg", "stop_reason": "end_turn", "content": [{"type": "text", "text": text}],
                                     "usage": usage or {"input_tokens": 3, "output_tokens": 2}})


@pytest.fixture
def make(tmp_path):
    def build(reply, memory=None):
        upstream = Upstream(reply)
        app = create_app(Settings(api_token=TOKEN, data_dir=tmp_path, models_file=tmp_path / "none.json"),
                         models={"claude-a": CLAUDE, "gpt-b": GPT}, transport=httpx.MockTransport(upstream),
                         memory=memory)
        return TestClient(app), upstream, tmp_path / "weimian-memory.sqlite3"
    return build


def chat(client, model="claude-a", headers=None, **extra):
    return client.post("/v1/chat/completions", headers={**AUTH, **(headers or {})},
                       json={"model": model, "messages": [{"role": "user", "content": "在吗"}], "stream": False, **extra})


def test_auth_required(make):
    client, upstream, _ = make(anthropic_ok())
    with client:
        assert client.get("/health").status_code == 200
        assert client.get("/v1/models").status_code == 401
        assert client.get("/v1/models", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.post("/v1/chat/completions", json={}).status_code == 401
        assert [m["id"] for m in client.get("/v1/models", headers=AUTH).json()["data"]] == ["claude-a", "gpt-b"]
    assert upstream.requests == []


def test_anthropic_round_trip_and_usage(make):
    client, upstream, db = make(anthropic_ok(usage={"input_tokens": 10, "cache_read_input_tokens": 50, "output_tokens": 4}))
    with client:
        r = chat(client, headers={"X-Weimian-Session-Id": "win-reroll-abcdef12"})
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == "你好"
    sent = upstream.requests[0]
    assert str(sent.url) == "https://relay.example/v1/messages"
    assert sent.headers["x-api-key"] == "sk-relaykey123456" and sent.headers["anthropic-version"] == "2023-06-01"
    body = json.loads(sent.content)
    assert body["model"] == "claude-real" and body["messages"][-1]["content"][-1]["cache_control"] == {"type": "ephemeral"}
    row = sqlite3.connect(db).execute(
        "select purpose, session, model, input_tokens, cache_read_tokens, output_tokens, status from model_calls").fetchone()
    assert row == ("chat", "win", "claude-a", 10, 50, 4, 200)


def test_openai_upstream_strips_private_fields(make):
    reply = httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "嗯"}}],
                                      "usage": {"prompt_tokens": 9, "completion_tokens": 1}})
    client, upstream, _ = make(reply)
    with client:
        r = client.post("/v1/chat/completions", headers=AUTH, json={"model": "gpt-b", "_x": 1, "messages": [
            {"role": "user", "content": "hi"},
            {"role": "system", "content": "现在是…", "_weimian_runtime_context": True}]})
    assert r.json()["model"] == "gpt-b"
    body = json.loads(upstream.requests[0].content)
    assert body["model"] == "gpt-real" and body["stream"] is False and "_x" not in body
    assert upstream.requests[0].headers["authorization"] == "Bearer sk-otherkey123456"
    assert "_weimian_runtime_context" not in json.dumps(body)
    assert body["messages"][0]["content"][0]["text"].startswith("<home_runtime_context>")


@pytest.mark.parametrize("status,expected", [(401, 502), (403, 502), (429, 429), (400, 400), (503, 502)])
def test_upstream_errors_mapped_and_key_not_echoed(make, status, expected):
    reply = httpx.Response(status, json={"error": {"message": "bad key sk-relaykey123456 额度不足"}})
    client, _, db = make(reply)
    with client:
        r = chat(client)
    assert r.status_code == expected
    message = r.json()["error"]["message"]
    assert "relay.example" in message and "额度不足" in message and "relaykey123456" not in message
    assert sqlite3.connect(db).execute("select status from model_calls").fetchone() == (expected,)


def test_upstream_timeout_and_connect_error(make):
    def boom(request):
        raise httpx.ReadTimeout("slow", request=request)
    client, _, _ = make(boom)
    with client:
        assert chat(client).status_code == 504

    def refused(request):
        raise httpx.ConnectError("no", request=request)
    client, _, _ = make(refused)
    with client:
        assert chat(client).status_code == 502


def test_bad_requests(make):
    client, upstream, _ = make(anthropic_ok())
    with client:
        assert chat(client, model="nope").status_code == 404
        assert chat(client, stream=True).status_code == 400
        assert client.post("/v1/chat/completions", headers=AUTH, json={"model": "claude-a", "messages": []}).status_code == 400
        assert client.post("/v1/chat/completions", headers=AUTH, content=b"not json").status_code == 400
    assert upstream.requests == []


def test_empty_upstream_reply_is_502(make):
    client, _, _ = make(httpx.Response(200, json={"content": []}))
    with client:
        assert chat(client).status_code == 502


def test_memory_hooks_only_on_memory_path(make):
    memory = Recorder()
    client, upstream, _ = make(anthropic_ok("嗯嗯"), memory=memory)
    with client:
        chat(client, headers={"X-Weimian-Session-Id": "win"})
        chat(client, headers={"X-Weimian-Session-Id": "plan", "X-Weimian-Internal-Caller": "memory-generation"})
    assert memory.calls == [("before", "win"), ("after", "win", "嗯嗯")]
    texts = [b["text"] for b in json.loads(upstream.requests[0].content)["messages"][0]["content"]]
    assert texts == ["在吗", "[召回内容]"]
    assert "[召回内容]" not in upstream.requests[1].content.decode()


def test_archive_failure_does_not_lose_reply(make):
    client, _, _ = make(anthropic_ok("还在"), memory=Recorder(fail_after=True))
    with client:
        r = chat(client, headers={"X-Weimian-Session-Id": "win"})
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == "还在"


def test_memory_not_archived_when_upstream_fails(make):
    memory = Recorder()
    client, _, _ = make(httpx.Response(500, text="oops"), memory=memory)
    with client:
        assert chat(client, headers={"X-Weimian-Session-Id": "win"}).status_code == 502
    assert memory.calls == [("before", "win")]


def test_message_id_header_links_a_voice_and_endpoint_serves_it(make):
    from weimian_memory import voices
    client, _, db = make(anthropic_ok("嗯嗯"), memory=Recorder())
    with client:
        chat(client, headers={"X-Weimian-Session-Id": "win", "X-Weimian-Message-Id": "m1"})
        chat(client, headers={"X-Weimian-Session-Id": "plan", "X-Weimian-Internal-Caller": "memory-generation",
                              "X-Weimian-Message-Id": "m2"})
        turn = persona.last_turn_key([{"role": "user", "content": "在吗"}])
        assert client.get("/weimian/voice/m1").status_code == 401
        assert client.get("/weimian/voice/m1", headers=AUTH).status_code == 404        # 还没评估完
        voices.save(db, "win", turn, "想她了", "tender")
        got = client.get("/weimian/voice/m1", headers=AUTH)
        assert got.status_code == 200 and got.json()["text"] == "想她了"
        assert client.get("/weimian/voice/m2", headers=AUTH).status_code == 404        # 直通路径不记
        chat(client, headers={"X-Weimian-Session-Id": "win-reroll-abcdef12", "X-Weimian-Message-Id": "m3"})
        assert client.get("/weimian/voice/m1", headers=AUTH).status_code == 404        # 重 roll 后旧的消失
