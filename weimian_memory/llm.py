"""后台用模型（整理 Event、防撤退）：走和网关同一套中转站，记用量，测试里换成假的。

用哪个模型：环境变量 WEIMIAN_MODEL_<任务>（如 WEIMIAN_MODEL_ORGANIZE），没有就用 WEIMIAN_MODEL_BACKGROUND；
值是 models.json 里的公开名。都没设就是 None，对应功能不跑（/health 能看到）。

遇到 429（限流）不立刻判失败：按 GatewayLLM.waits 等一会儿再试，每次实际请求各记一条用量。
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Protocol

import httpx

from . import protocol, upstream, usage
from .models import Model


log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """模型调用失败；文字里不含密钥（upstream 已经去掉）。"""


@dataclass
class Reply:
    text: str
    usage: dict[str, int] = field(default_factory=dict)


class LLM(Protocol):
    model: str

    async def complete(self, purpose: str, system: str, user: str, *, max_tokens: int = 4096,
                       temperature: float | None = None, session: str = "") -> Reply:
        ...


@dataclass
class GatewayLLM:
    """不加提示缓存断点：后台调用每次提示都不一样，写缓存要多付 25%（11-01 试跑 8 次写了 6.2 万 tokens）。

    429（限流）按 waits 依次等一会儿再试（默认 15、30、60 秒，最多多试 3 次）；别的错误一次就失败。
    waits 给空元组就不等不重试；sleep 在测试里换成不真等的。
    """
    database: Path
    target: Model
    client: httpx.AsyncClient | None = None
    waits: tuple[float, ...] = (15, 30, 60)
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

    def __post_init__(self):
        # 默认不自动打断点；调用方给 cached_prefix 时，只在那一段末尾打一个（模型本身支持显式缓存才打）
        self.cacheable = self.target.protocol == "anthropic" and self.target.prompt_cache == "explicit"
        self.target = dataclasses.replace(self.target, prompt_cache="")

    @property
    def model(self) -> str:
        return self.target.name

    async def complete(self, purpose, system, user, *, max_tokens=4096, temperature=None, session="", cached_prefix=""):
        """cached_prefix：多次调用共用的长前缀（如同一段聊天），放在 user 前面；支持缓存的模型只在它末尾打缓存断点。"""
        content: str | list = user
        if cached_prefix:
            content = ([{"type": "text", "text": cached_prefix, "_cache": True}, {"type": "text", "text": user}]
                       if self.cacheable else f"{cached_prefix}\n\n{user}")
        payload = {"model": self.target.name, "max_tokens": max_tokens,
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
        if temperature is not None:
            payload["temperature"] = temperature
        client = self.client or httpx.AsyncClient()
        try:
            for wait in (*self.waits, None):        # 最后一轮的 wait 是 None：再遇到 429 就不等了
                started, status, result = time.monotonic(), 200, None
                try:
                    result = await upstream.complete(client, self.target, payload, default_max_tokens=max_tokens)
                    break
                except upstream.UpstreamError as exc:
                    status = exc.status
                    if status != 429 or wait is None:
                        raise LLMError(exc.message) from None
                finally:
                    usage.record(self.database, purpose=purpose, session=session, model=self.target.name,
                                 host=self.target.host, usage=result.usage if result else None,
                                 ms=int((time.monotonic() - started) * 1000), status=status)
                await self.sleep(wait)
        finally:
            if self.client is None:
                await client.aclose()
        message = result.body["choices"][0]["message"]
        return Reply(protocol.text_of(message.get("content")), result.usage)


@dataclass
class FallbackLLM:
    """主模型失败（429 已按 GatewayLLM.waits 等过）就换备用模型再试一次；备用也失败，报备用的错。"""
    primary: LLM
    backup: LLM

    @property
    def model(self) -> str:
        return self.primary.model

    async def complete(self, purpose: str, system: str, user: str, **kwargs) -> Reply:
        try:
            return await self.primary.complete(purpose, system, user, **kwargs)
        except LLMError as exc:
            log.warning("后台模型 %s 失败（%s），换备用 %s 再试一次", self.primary.model, str(exc)[:120], self.backup.model)
            return await self.backup.complete(purpose, system, user, **kwargs)


def for_task(task: str, database: Path, models: dict[str, Model], env: dict | None = None) -> LLM | None:
    """备用：WEIMIAN_MODEL_BACKGROUND_FALLBACK（models.json 公开名），和主模型不同且配了才用。"""
    env = os.environ if env is None else env
    name = env.get(f"WEIMIAN_MODEL_{task.upper()}", "").strip() or env.get("WEIMIAN_MODEL_BACKGROUND", "").strip()
    if name not in models:
        return None
    backup = env.get("WEIMIAN_MODEL_BACKGROUND_FALLBACK", "").strip()
    primary = GatewayLLM(database, models[name])
    return FallbackLLM(primary, GatewayLLM(database, models[backup])) if backup in models and backup != name else primary


class FakeLLM:
    """测试用：按顺序回放写好的回复（字符串或函数(system, user) -> 字符串），记下每次收到的提示。"""
    model = "fake-llm"

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    async def complete(self, purpose, system, user, *, max_tokens=4096, temperature=None, session="", cached_prefix=""):
        self.calls.append({"purpose": purpose, "system": system, "user": user, "session": session,
                           "cached_prefix": cached_prefix})
        if not self.replies:
            raise LLMError("FakeLLM 没有准备回复")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        text = reply(system, user) if callable(reply) else reply
        return Reply(text, {"input": len(system) + len(user), "output": len(text)})
