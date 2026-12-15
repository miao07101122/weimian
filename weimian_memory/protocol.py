"""OpenAI chat completions ⇄ Anthropic messages 互转，以及 Home 的运行时上下文处理。

Home 只说 OpenAI 格式；线上 20 个模型里 16 个是 Anthropic 协议的中转站。
这里只做非流式（Home 的聊天、自由活动、整理都用 stream=false）。
"""
from __future__ import annotations

import json
import time
from copy import deepcopy
from typing import Any

RUNTIME_KEY = "_weimian_runtime_context"
CACHEABLE = {"text", "image", "document", "tool_result", "tool_use"}
STOP_REASONS = {"end_turn": "stop", "stop_sequence": "stop", "tool_use": "tool_calls", "max_tokens": "length"}


class ProtocolError(ValueError):
    """上游返回的东西没法转成一条有效回复。"""


# ---------- Home 的运行时上下文 ----------

def is_runtime_context(message: Any) -> bool:
    return isinstance(message, dict) and message.get("role") == "system" and message.get(RUNTIME_KEY) is True


def anchor_runtime_context(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把末尾的时间/消息索引挪进最后一条真正的用户话前面。

    这样 system 前缀每轮不变，提示缓存才能命中；工具续轮时也还在本轮用户话里。
    没有可挂的用户话时，退回成普通 system 消息（去掉标记）。
    """
    runtime = [m for m in messages if is_runtime_context(m)]
    if not runtime:
        return messages
    text = "\n\n".join(m["content"] for m in runtime if isinstance(m.get("content"), str) and m["content"])
    rest = [deepcopy(m) for m in messages if not is_runtime_context(m)]
    block = {"type": "text", "text": f"<home_runtime_context>\n{text}\n</home_runtime_context>"}
    for message in reversed(rest):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            message["content"] = [block, {"type": "text", "text": content}]
            return rest
        if isinstance(content, list):
            message["content"] = [block, *content]
            return rest
        break
    return rest + [{"role": "system", "content": text}]


def strip_private_keys(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """去掉 `_` 开头的内部字段，免得中转站拒收。"""
    return [{k: v for k, v in m.items() if not str(k).startswith("_")} for m in messages if isinstance(m, dict)]


# ---------- OpenAI → Anthropic ----------

def text_of(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "\n".join(p for p in parts if p)
    return str(content)


def _image_block(url: str) -> dict[str, Any]:
    if url.startswith("data:") and ";base64," in url:
        header, data = url.split(";base64,", 1)
        media_type = header.removeprefix("data:") or "image/png"
        return {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}}
    return {"type": "image", "source": {"type": "url", "url": url}}


def user_blocks(content: Any) -> list[dict[str, Any]]:
    if content is None:
        return []
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    if not isinstance(content, list):
        return [{"type": "text", "text": str(content)}]
    blocks: list[dict[str, Any]] = []
    for item in content:
        if isinstance(item, str):
            if item:
                blocks.append({"type": "text", "text": item})
            continue
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "text":
            if item.get("text"):
                blocks.append({"type": "text", "text": str(item["text"])})
                if item.get("_cache") is True:   # 记忆服务后台调用自己标的缓存点（私有键，Home 不发）
                    blocks[-1]["cache_control"] = {"type": "ephemeral"}
        elif kind == "image_url":
            image = item.get("image_url")
            url = str(image.get("url") if isinstance(image, dict) else image or "").strip()
            if url:
                blocks.append(_image_block(url))
        elif kind in {"image", "document"} and isinstance(item.get("source"), dict):
            blocks.append({"type": kind, "source": item["source"]})
    return blocks


def thinking_blocks(details: Any) -> list[dict[str, Any]]:
    """Home 存下来的 reasoning_details 原样还给 Anthropic（工具续轮必须带签名）。"""
    blocks: list[dict[str, Any]] = []
    for detail in details if isinstance(details, list) else []:
        if not isinstance(detail, dict):
            continue
        if detail.get("format") not in (None, "", "anthropic-claude-v1"):
            continue
        if detail.get("type") == "reasoning.text" and isinstance(detail.get("signature"), str) and detail["signature"]:
            blocks.append({"type": "thinking", "thinking": str(detail.get("text") or ""), "signature": detail["signature"]})
        elif detail.get("type") == "reasoning.encrypted" and isinstance(detail.get("data"), str) and detail["data"]:
            blocks.append({"type": "redacted_thinking", "data": detail["data"]})
    return blocks


def _arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def assistant_blocks(message: dict[str, Any]) -> list[dict[str, Any]]:
    blocks = thinking_blocks(message.get("reasoning_details"))
    text = text_of(message.get("content"))
    if text:
        blocks.append({"type": "text", "text": text})
    for index, call in enumerate(message.get("tool_calls") or []):
        function = call.get("function") if isinstance(call, dict) else None
        if not isinstance(function, dict) or not function.get("name"):
            continue
        blocks.append({
            "type": "tool_use",
            "id": str(call.get("id") or f"call_{index}"),
            "name": str(function["name"]),
            "input": _arguments(function.get("arguments")),
        })
    return blocks


def anthropic_tools(tools: Any) -> list[dict[str, Any]]:
    converted = []
    for tool in tools if isinstance(tools, list) else []:
        if not isinstance(tool, dict):
            continue
        function = tool.get("function") if tool.get("type") == "function" else tool
        if not isinstance(function, dict) or not str(function.get("name") or "").strip():
            continue
        item = {
            "name": str(function["name"]).strip(),
            "input_schema": function.get("parameters") or function.get("input_schema") or {"type": "object"},
        }
        if str(function.get("description") or "").strip():
            item["description"] = str(function["description"]).strip()
        converted.append(item)
    return converted


def anthropic_tool_choice(choice: Any) -> dict[str, Any] | None:
    if isinstance(choice, str):
        return {"auto": {"type": "auto"}, "required": {"type": "any"}, "none": {"type": "none"}}.get(choice)
    if isinstance(choice, dict) and choice.get("type") == "function":
        name = str((choice.get("function") or {}).get("name") or "").strip()
        if name:
            return {"type": "tool", "name": name}
    return None


def _merge_same_role(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """相邻同角色合成一条（多个工具结果必须放在同一条 user 里）。"""
    merged: list[dict[str, Any]] = []
    for message in messages:
        if merged and merged[-1]["role"] == message["role"]:
            merged[-1]["content"].extend(message["content"])
        else:
            merged.append({"role": message["role"], "content": list(message["content"])})
    return merged


def to_anthropic(payload: dict[str, Any], model_name: str, *, default_max_tokens: int,
                 cache_control: dict[str, str] | None = None) -> dict[str, Any]:
    system: list[str] = []
    turns: list[dict[str, Any]] = []
    for message in payload.get("messages") or []:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if role == "system":
            text = text_of(message.get("content")).strip()
            if text and not turns:
                system.append(text)
            elif text:
                # 夹在聊天历史中间的 system（比如某条消息的视频内容）留在原位，当成用户侧的附注；
                # 以前统统挪进 system，历史窗口一动 system 就变，整段提示缓存都失效（11-12 查到）
                turns.append({"role": "user", "content": [{"type": "text", "text": f"<system_note>\n{text}\n</system_note>"}]})
        elif role == "tool":
            tool_id = str(message.get("tool_call_id") or "").strip()
            if tool_id:
                turns.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": tool_id, "content": text_of(message.get("content"))}]})
        elif role == "user":
            blocks = user_blocks(message.get("content"))
            if blocks:
                turns.append({"role": "user", "content": blocks})
        elif role == "assistant":
            blocks = assistant_blocks(message)
            if blocks:
                turns.append({"role": "assistant", "content": blocks})
    try:
        max_tokens = int(payload.get("max_tokens") or payload.get("max_completion_tokens") or default_max_tokens)
    except (TypeError, ValueError):
        max_tokens = default_max_tokens
    body: dict[str, Any] = {"model": model_name, "max_tokens": max(1, max_tokens), "messages": _merge_same_role(turns)}
    if system:
        body["system"] = [{"type": "text", "text": "\n\n".join(system)}]
    for field in ("temperature", "top_p"):
        if field in payload:
            body[field] = payload[field]
    if payload.get("stop"):
        body["stop_sequences"] = payload["stop"] if isinstance(payload["stop"], list) else [payload["stop"]]
    if isinstance(payload.get("thinking"), dict):
        body["thinking"] = deepcopy(payload["thinking"])
    tools = anthropic_tools(payload.get("tools"))
    if tools:
        body["tools"] = tools
        choice = anthropic_tool_choice(payload.get("tool_choice"))
        if choice:
            body["tool_choice"] = choice
    if cache_control:
        apply_cache_breakpoints(body, cache_control)
    return body


def apply_cache_breakpoints(body: dict[str, Any], control: dict[str, str]) -> None:
    """最多 4 个缓存断点：工具表末尾、system 末尾、本轮用户话之前、最后一块。

    召回内容和时间都在本轮用户话里，所以它们变了也不会让更早的历史失效。
    """
    marks: list[dict[str, Any]] = []
    if body.get("tools"):
        marks.append(body["tools"][-1])
    system = [b for b in body.get("system") or [] if b.get("type") in CACHEABLE]
    if system:
        marks.append(system[-1])
    ends: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for message in body.get("messages") or []:
        blocks = [b for b in message["content"] if isinstance(b, dict) and b.get("type") in CACHEABLE]
        if blocks:
            ends.append((message, blocks[-1]))
    if ends:
        last_user = next((i for i in range(len(ends) - 1, -1, -1)
                          if ends[i][0]["role"] == "user"
                          and any(b.get("type") != "tool_result" for b in ends[i][0]["content"])), None)
        if last_user:
            marks.append(ends[last_user - 1][1])
        elif len(ends) > 1:
            marks.append(ends[-2][1])
        marks.append(ends[-1][1])
    seen: set[int] = set()
    for block in marks:
        if id(block) not in seen:
            block["cache_control"] = dict(control)
            seen.add(id(block))


# ---------- Anthropic → OpenAI ----------

def from_anthropic(body: Any, public_model: str) -> dict[str, Any]:
    if not isinstance(body, dict) or not isinstance(body.get("content"), list):
        raise ProtocolError("上游没有返回 content")
    texts: list[str] = []
    calls: list[dict[str, Any]] = []
    details: list[dict[str, Any]] = []
    for index, block in enumerate(body["content"]):
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        if kind == "text" and block.get("text"):
            texts.append(str(block["text"]))
        elif kind == "thinking":
            details.append({"type": "reasoning.text", "text": str(block.get("thinking") or ""),
                            "signature": block.get("signature"), "format": "anthropic-claude-v1",
                            "index": len(details)})
        elif kind == "redacted_thinking":
            details.append({"type": "reasoning.encrypted", "data": str(block.get("data") or ""),
                            "format": "anthropic-claude-v1", "index": len(details)})
        elif kind == "tool_use" and block.get("name"):
            calls.append({"id": str(block.get("id") or f"call_{index}"), "type": "function",
                          "function": {"name": str(block["name"]),
                                       "arguments": json.dumps(block.get("input") if isinstance(block.get("input"), dict) else {},
                                                               ensure_ascii=False)}})
    if not texts and not calls and not details:
        raise ProtocolError("上游回复是空的")
    message: dict[str, Any] = {"role": "assistant", "content": "\n".join(texts) if texts else None}
    reasoning = "\n\n".join(d["text"] for d in details if d.get("text"))
    if reasoning:
        message["reasoning_content"] = reasoning
    if details:
        message["reasoning_details"] = details
    if calls:
        message["tool_calls"] = calls
    usage = anthropic_usage(body.get("usage"))
    return {
        "id": str(body.get("id") or ""),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": public_model,
        "choices": [{"index": 0, "message": message, "finish_reason": STOP_REASONS.get(body.get("stop_reason"), "stop")}],
        "usage": {"prompt_tokens": usage["input"] + usage["cache_read"] + usage["cache_write"],
                  "completion_tokens": usage["output"],
                  "total_tokens": usage["input"] + usage["cache_read"] + usage["cache_write"] + usage["output"],
                  "prompt_tokens_details": {"cached_tokens": usage["cache_read"]},
                  "cache_read_input_tokens": usage["cache_read"],
                  "cache_creation_input_tokens": usage["cache_write"]},
    }


def anthropic_usage(raw: Any) -> dict[str, int]:
    raw = raw if isinstance(raw, dict) else {}
    return {"input": int(raw.get("input_tokens") or 0), "cache_read": int(raw.get("cache_read_input_tokens") or 0),
            "cache_write": int(raw.get("cache_creation_input_tokens") or 0), "output": int(raw.get("output_tokens") or 0)}


def openai_usage(raw: Any) -> dict[str, int]:
    raw = raw if isinstance(raw, dict) else {}
    prompt = int(raw.get("prompt_tokens") or 0)
    read = int((raw.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    return {"input": max(0, prompt - read), "cache_read": read, "cache_write": 0,
            "output": int(raw.get("completion_tokens") or 0)}
