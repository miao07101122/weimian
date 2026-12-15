import json

import pytest

from weimian_memory import protocol as p

RT = {"role": "system", "content": "现在是 2026-11-01 13:00", p.RUNTIME_KEY: True}


def test_runtime_context_moves_into_last_user_turn():
    msgs = [{"role": "system", "content": "人设"}, {"role": "user", "content": "早"},
            {"role": "assistant", "content": "早呀"}, {"role": "user", "content": "在吗"}, RT]
    out = p.anchor_runtime_context(msgs)
    assert [m["role"] for m in out] == ["system", "user", "assistant", "user"]
    assert out[-1]["content"][0]["text"].startswith("<home_runtime_context>\n现在是")
    assert out[-1]["content"][1] == {"type": "text", "text": "在吗"}
    assert msgs[3]["content"] == "在吗"  # 不改调用方的原列表


def test_runtime_context_stays_on_user_turn_during_tool_continuation():
    msgs = [{"role": "user", "content": "查天气"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "function": {"name": "w", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "晴"}, RT]
    out = p.anchor_runtime_context(msgs)
    assert out[0]["content"][0]["text"].startswith("<home_runtime_context>")
    assert out[2]["role"] == "tool"


def test_runtime_context_without_user_falls_back_to_plain_system():
    out = p.anchor_runtime_context([{"role": "system", "content": "人设"}, RT])
    assert out[-1] == {"role": "system", "content": "现在是 2026-11-01 13:00"}


def tool_round():
    return [
        {"role": "system", "content": "人设"},
        {"role": "system", "content": "规则"},
        {"role": "user", "content": [{"type": "text", "text": "看图"},
                                     {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,QUJD"}}]},
        {"role": "assistant", "content": "我看看",
         "reasoning_details": [{"type": "reasoning.text", "text": "想", "signature": "sig", "format": "anthropic-claude-v1"},
                               {"type": "reasoning.text", "text": "没签名的丢掉"}],
         "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "a", "arguments": '{"x": 1}'}},
                        {"id": "c2", "type": "function", "function": {"name": "b", "arguments": "坏json"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "结果1"},
        {"role": "tool", "tool_call_id": "c2", "content": "结果2"},
    ]


def test_to_anthropic_converts_a_tool_round():
    body = p.to_anthropic({"messages": tool_round(), "tools": [{"type": "function", "function": {
        "name": "a", "description": "工具a", "parameters": {"type": "object"}}}], "tool_choice": "auto",
        "temperature": 0.7}, "claude-x", default_max_tokens=1024)
    assert body["model"] == "claude-x" and body["max_tokens"] == 1024 and body["temperature"] == 0.7
    assert body["system"] == [{"type": "text", "text": "人设\n\n规则"}]
    user, assistant, results = body["messages"]
    assert user["content"][1] == {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"}}
    assert [b["type"] for b in assistant["content"]] == ["thinking", "text", "tool_use", "tool_use"]
    assert assistant["content"][0] == {"type": "thinking", "thinking": "想", "signature": "sig"}
    assert assistant["content"][2]["input"] == {"x": 1} and assistant["content"][3]["input"] == {}
    assert results["role"] == "user" and [b["tool_use_id"] for b in results["content"]] == ["c1", "c2"]
    assert body["tools"] == [{"name": "a", "input_schema": {"type": "object"}, "description": "工具a"}]
    assert body["tool_choice"] == {"type": "auto"}
    assert "cache_control" not in json.dumps(body)


def test_to_anthropic_drops_empty_assistant_and_merges_users():
    body = p.to_anthropic({"messages": [{"role": "user", "content": "一"}, {"role": "assistant", "content": ""},
                                        {"role": "user", "content": "二"}], "max_tokens": 4000},
                          "m", default_max_tokens=1024)
    assert body["max_tokens"] == 4000
    assert body["messages"] == [{"role": "user", "content": [{"type": "text", "text": "一"}, {"type": "text", "text": "二"}]}]


def test_cache_breakpoints_at_most_four_and_before_current_user_turn():
    msgs = [{"role": "system", "content": "人设"}]
    for i in range(3):
        msgs += [{"role": "user", "content": f"问{i}"}, {"role": "assistant", "content": f"答{i}"}]
    msgs.append({"role": "user", "content": "现在的问题"})
    body = p.to_anthropic({"messages": msgs, "tools": [{"type": "function", "function": {"name": "t"}}]},
                          "m", default_max_tokens=1024, cache_control={"type": "ephemeral"})
    marked = [b for m in body["messages"] for b in m["content"] if "cache_control" in b]
    assert body["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert body["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert [b["text"] for b in marked] == ["答2", "现在的问题"]


def test_from_anthropic_maps_text_thinking_tools_and_usage():
    out = p.from_anthropic({"id": "msg_1", "stop_reason": "tool_use", "content": [
        {"type": "thinking", "thinking": "嗯", "signature": "s"},
        {"type": "text", "text": "好"},
        {"type": "tool_use", "id": "t1", "name": "search", "input": {"q": "狗"}}],
        "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "cache_creation_input_tokens": 5, "output_tokens": 7}},
        "公开名")
    msg = out["choices"][0]["message"]
    assert out["model"] == "公开名" and out["choices"][0]["finish_reason"] == "tool_calls"
    assert msg["content"] == "好" and msg["reasoning_content"] == "嗯"
    assert msg["reasoning_details"][0]["signature"] == "s"
    assert json.loads(msg["tool_calls"][0]["function"]["arguments"]) == {"q": "狗"}
    assert out["usage"]["prompt_tokens"] == 105 and out["usage"]["prompt_tokens_details"]["cached_tokens"] == 90


def test_reasoning_details_round_trip():
    out = p.from_anthropic({"content": [{"type": "thinking", "thinking": "嗯", "signature": "s"},
                                        {"type": "redacted_thinking", "data": "xx"}, {"type": "text", "text": "好"}]}, "m")
    blocks = p.assistant_blocks(out["choices"][0]["message"])
    assert blocks == [{"type": "thinking", "thinking": "嗯", "signature": "s"},
                      {"type": "redacted_thinking", "data": "xx"}, {"type": "text", "text": "好"}]


@pytest.mark.parametrize("body", [{}, {"content": []}, {"content": [{"type": "text", "text": ""}]}])
def test_from_anthropic_rejects_empty(body):
    with pytest.raises(p.ProtocolError):
        p.from_anthropic(body, "m")


def test_cache_breakpoint_stays_before_user_turn_during_tool_continuation():
    msgs = [{"role": "user", "content": "旧问题"}, {"role": "assistant", "content": "旧回答"},
            {"role": "user", "content": "现在"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "function": {"name": "w", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "晴"}]
    body = p.to_anthropic({"messages": msgs}, "m", default_max_tokens=1024, cache_control={"type": "ephemeral"})
    marked = [b for m in body["messages"] for b in m["content"] if "cache_control" in b]
    # 断点在"现在"这轮之前（旧回答）和最后一块（工具结果），不是工具调用那块
    assert [(b["type"], b.get("text") or b.get("tool_use_id")) for b in marked] == [("text", "旧回答"), ("tool_result", "c1")]


def test_system_messages_inside_history_stay_in_place_so_cache_prefix_is_stable():
    """开头的 system 进 system；夹在历史里的（视频内容、看图结果）留原位当用户侧附注，历史窗口动了 system 也不变。"""
    from weimian_memory import protocol
    payload = {"messages": [{"role": "system", "content": "人设"}, {"role": "user", "content": "看这个视频"},
                            {"role": "system", "content": "视频内容：猫"}, {"role": "assistant", "content": "好猫"},
                            {"role": "user", "content": "嗯"}]}
    body = protocol.to_anthropic(payload, "m", default_max_tokens=10)
    assert body["system"] == [{"type": "text", "text": "人设"}]
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]
    assert "视频内容：猫" in body["messages"][0]["content"][-1]["text"]
