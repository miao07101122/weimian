"""每天定点跑的后台活（整理 Event、认知、去重、备份等）：服务里一个循环，每分钟看一眼，到点且今天没跑过就跑。

上次跑的日期和结果记在 meta（job:<名字>），服务重启也不会一天跑两次；没到点、没配置就不跑。
出错只记日志和 meta，不影响聊天。
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable

from . import store

log = logging.getLogger(__name__)
BEIJING = timezone(timedelta(hours=8))


@dataclass
class Job:
    name: str
    hour: int                                   # 北京时间几点以后跑（当天只跑一次）
    run: Callable[[], Awaitable[dict]]
    hourly: bool = False                        # 每小时都跑一次（自己判断时间窗，比如只在某几个小时内才干活）


def last(path, name: str) -> dict:
    with store.reading(path) as conn:
        row = conn.execute("SELECT value FROM meta WHERE key=?", ("job:" + name,)).fetchone()
    return json.loads(row[0]) if row else {}


def _save(path, name: str, value: dict) -> None:
    with store.transaction(path) as conn:
        conn.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     ("job:" + name, store.dumps(value)))


async def run_due(path, jobs: list[Job], now: datetime | None = None) -> list[str]:
    now = (now or datetime.now(BEIJING)).astimezone(BEIJING)
    ran = []
    for job in jobs:
        slot = now.strftime("%Y-%m-%dT%H") if job.hourly else now.date().isoformat()
        if now.hour < job.hour or last(path, job.name).get("day") == slot:
            continue
        _save(path, job.name, {"day": slot, "status": "running", "at": store.now()})
        try:
            result = await job.run()
            _save(path, job.name, {"day": slot, "status": "ok", "at": store.now(), "result": result})
        except Exception as exc:
            log.exception("定时任务 %s 出错", job.name)
            _save(path, job.name, {"day": slot, "status": "error", "at": store.now(), "error": type(exc).__name__})
        ran.append(job.name)
    return ran


async def loop(path, jobs: list[Job], every: float = 60) -> None:
    while True:
        try:
            await run_due(path, jobs)
        except Exception:
            log.exception("定时循环出错")
        await asyncio.sleep(every)


def organize_job(path, llm, sessions: list[str], *, embedder=None, names: dict | None = None, hour: int = 4,
                 lookback_days: int = 3) -> Job:
    """整理最近几天还没整理的主私聊。起点 meta organize_since（切换时设成旧系统整理到的时间）；没设就不跑，免得把
    几个月的历史全整理一遍花钱。"""
    from . import organize

    async def run() -> dict:
        if not llm:
            return {"status": "off", "note": "整理已停用或没配模型"}
        with store.reading(path) as conn:
            row = conn.execute("SELECT value FROM meta WHERE key='organize_since'").fetchone()
        if row is None:
            return {"status": "not_started", "note": "meta 里没有 organize_since"}
        now = datetime.now(timezone.utc).timestamp()
        since = max(float(row[0]), now - lookback_days * 86400)
        got = await organize.run(path, llm, sessions, since=since, now=now, embedder=embedder, names=names)
        return {k: (len(v) if k == "events" else v) for k, v in got.items()}
    return Job("organize", hour, run)
