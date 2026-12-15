"""每天定点跑（scheduler.py）：到点才跑、一天一次、出错记下、整理没设起点不跑。"""
import asyncio
import json
from datetime import datetime

import httpx
from fastapi.testclient import TestClient

from weimian_memory import scheduler, store
from weimian_memory.app import create_app
from weimian_memory.config import Settings
from weimian_memory.llm import FakeLLM
from tests.test_app import TOKEN
from tests.test_organize import MAIN, NAMES, chat, reply, setup, NEW


def at(hm, day="2026-11-02"):
    return datetime.fromisoformat(f"{day}T{hm}:00+08:00")


def test_runs_after_hour_once_per_day_and_records_errors(tmp_path):
    path = tmp_path / "m.sqlite3"
    store.init(path)
    calls = []

    async def ok():
        calls.append("ok")
        return {"n": 1}

    async def bad():
        raise RuntimeError("坏了")
    jobs = [scheduler.Job("a", 4, ok), scheduler.Job("b", 4, bad)]
    assert asyncio.run(scheduler.run_due(path, jobs, at("03:59"))) == []
    assert asyncio.run(scheduler.run_due(path, jobs, at("04:01"))) == ["a", "b"]
    assert asyncio.run(scheduler.run_due(path, jobs, at("23:00"))) == []           # 当天不再跑（重启也一样，记在库里）
    assert asyncio.run(scheduler.run_due(path, jobs, at("04:00", "2026-11-03"))) == ["a", "b"]
    assert calls == ["ok", "ok"]
    assert scheduler.last(path, "a")["result"] == {"n": 1} and scheduler.last(path, "b")["error"] == "RuntimeError"


def test_organize_job_needs_start_point(tmp_path):
    path = setup(tmp_path, chat(day="30"))
    llm = FakeLLM(reply(NEW))
    job = scheduler.organize_job(path, llm, [MAIN], names=NAMES, lookback_days=10000)
    assert asyncio.run(job.run())["status"] == "not_started" and llm.calls == []
    with store.transaction(path) as conn:
        conn.execute("INSERT INTO meta VALUES ('organize_since', ?)", (str(datetime.fromisoformat("2026-10-30T00:00:00+08:00").timestamp()),))
    got = asyncio.run(job.run())
    assert got["done"] == 1 and got["events"] == 1


def test_health_shows_jobs_and_failed_segments(tmp_path):
    async def ok():
        return {"n": 1}
    app = create_app(Settings(api_token=TOKEN, data_dir=tmp_path, models_file=tmp_path / "none.json"), models={},
                     transport=httpx.MockTransport(lambda r: httpx.Response(500)), jobs=[scheduler.Job("organize", 0, ok)])
    with TestClient(app) as client:
        asyncio.run(scheduler.run_due(tmp_path / "weimian-memory.sqlite3", [scheduler.Job("organize", 0, ok)]))
        with store.transaction(tmp_path / "weimian-memory.sqlite3") as conn:
            conn.execute("INSERT INTO organize_segments VALUES ('s:1','s',1,1,0,0,1,'failed','[]','x',1,'m','t')")
        health = client.get("/health").json()
    assert health["jobs"]["organize"]["status"] == "ok" and health["organize_failed_segments"] == 1


def test_hourly_job_runs_once_per_hour(tmp_path):
    path = tmp_path / "m.sqlite3"
    store.init(path)
    n = []

    async def tick():
        n.append(1)
        return {}
    job = [scheduler.Job("hourly_demo", 0, tick, hourly=True)]
    for hm in ("04:01", "04:40", "05:02", "05:59", "06:00"):
        asyncio.run(scheduler.run_due(path, job, at(hm)))
    assert len(n) == 3
