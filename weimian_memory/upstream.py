"""调中转站：按协议拼请求，统一返回 OpenAI 格式。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import httpx

from . import protocol
from .models import Model

KEYLIKE = re.compile(r"(sk-|Bearer\s+)[A-Za-z0-9_\-]{6,}")


@dataclass
class UpstreamError(Exception):
    status: int       # 返回给 Home 的状态码
    message: str      # 给人看的短原因（已去掉疑似密钥）

    def __str__(self) -> str:
        return f"{self.status} {self.message}"


@dataclass
class Result:
    body: dict[str, Any]          # OpenAI chat.completion
    usage: dict[str, int]         # input / cache_read / cache_write / output


def _detail(response: httpx.Response) -> str:
    text = response.text[:2000]
    try:
        data = json.loads(text)
        error = data.get("error") if isinstance(data, dict) else None
        if isinstance(error, dict):
            text = str(error.get("message") or error.get("type") or "")
        elif isinstance(data, dict):
            text = str(data.get("message") or data.get("detail") or error or "")
    except (json.JSONDecodeError, AttributeError):
        if "<html" in text.lower() or "<!doctype" in text.lower():
            text = ""
    return KEYLIKE.sub(r"\1***", text.replace("\n", " ").strip())[:300]


def _status_for_home(upstream_status: int) -> int:
    # 中转站的 401/403 是"中转站的 key 不行"，不能让 Home 以为是它自己的令牌错了
    if upstream_status in {401, 403} or upstream_status >= 500:
        return 502
    return upstream_status


def build_request(model: Model, payload: dict[str, Any], *, default_max_tokens: int) -> tuple[str, dict[str, str], dict[str, Any]]:
    messages = protocol.anchor_runtime_context(list(payload.get("messages") or []))
    payload = {**payload, "messages": messages}
    if model.protocol == "anthropic":
        control = None
        if model.prompt_cache == "explicit":
            control = {"type": "ephemeral", **({"ttl": "1h"} if model.cache_ttl == "1h" else {})}
        body = protocol.to_anthropic(payload, model.model, default_max_tokens=default_max_tokens, cache_control=control)
        headers = {"x-api-key": model.api_key, "anthropic-version": "2023-06-01"}
        return f"{model.base_url}/messages", headers, body
    body = {k: v for k, v in payload.items() if not str(k).startswith("_")}
    body.update(model=model.model, stream=False, messages=protocol.strip_private_keys(messages))
    return f"{model.base_url}/chat/completions", {"Authorization": f"Bearer {model.api_key}"}, body


async def complete(client: httpx.AsyncClient, model: Model, payload: dict[str, Any], *, default_max_tokens: int) -> Result:
    url, headers, body = build_request(model, payload, default_max_tokens=default_max_tokens)
    try:
        response = await client.post(url, headers=headers, json=body,
                                     timeout=httpx.Timeout(model.timeout_seconds, connect=15, pool=15))
    except httpx.TimeoutException as exc:
        raise UpstreamError(504, f"{model.host} 超时") from exc
    except httpx.HTTPError as exc:
        raise UpstreamError(502, f"连不上 {model.host}") from exc
    if not response.is_success:
        detail = _detail(response).replace(model.api_key, "***")
        raise UpstreamError(_status_for_home(response.status_code),
                            f"{model.host} 返回 {response.status_code}" + (f"：{detail}" if detail else ""))
    try:
        data = response.json()
    except ValueError as exc:
        raise UpstreamError(502, f"{model.host} 返回的不是 JSON") from exc
    try:
        if model.protocol == "anthropic":
            out = protocol.from_anthropic(data, model.name)
            return Result(out, protocol.anthropic_usage(data.get("usage")))
        choices = data.get("choices") if isinstance(data, dict) else None
        if not choices or not isinstance(choices[0].get("message"), dict):
            raise protocol.ProtocolError("上游没有返回 choices")
        data["model"] = model.name
        return Result(data, protocol.openai_usage(data.get("usage")))
    except protocol.ProtocolError as exc:
        raise UpstreamError(502, f"{model.host}：{exc}") from exc
