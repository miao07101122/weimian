"""Home 断开时取消上游请求（故障排查 修复2）。

之前 /v1/chat/completions 直接 await 上游（非流式 client.post），Home 超时/取消断开后，
网关照样等上游返回，上游照常计费、结果没人收。这里把上游调用放进 task，
另开一个 task 定时查 request.is_disconnected()，谁先结束按谁算：
先断开就取消上游 task（httpx 会关掉到中转站的连接），抛 ClientGone。
"""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, TypeVar

T = TypeVar("T")
POLL_SECONDS = 1.0


class ClientGone(Exception):
    """Home 在上游返回前断开了连接，上游请求已取消。"""


async def _watch(request: Any, poll: float) -> None:
    while True:
        if await request.is_disconnected():
            return
        await asyncio.sleep(poll)


async def run_unless_disconnected(request: Any, work: Awaitable[T], *, poll: float | None = None) -> T:
    """跑 work；Home 先断开就取消 work 并抛 ClientGone。work 自己的异常原样抛出。"""
    task = asyncio.ensure_future(work)
    watcher = asyncio.ensure_future(_watch(request, POLL_SECONDS if poll is None else poll))
    try:
        done, _ = await asyncio.wait({task, watcher}, return_when=asyncio.FIRST_COMPLETED)
        if task in done:
            return task.result()
        task.cancel()
        try:
            await task
        except BaseException:      # 取消/上游报错都不要了，Home 已经不在
            pass
        raise ClientGone()
    finally:
        watcher.cancel()
        if not task.done():        # 处理函数自己被取消时也别留孤儿上游请求
            task.cancel()
