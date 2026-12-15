"""t5m 任务1：现有重复扫描以前没人调度，duplicate_pairs 一直是空的；现在每天跑一次（不调模型）。"""
import asyncio
from datetime import datetime

from weimian_memory import duplicates, scheduler, store
from tests.test_tools_write import call, make


def _two_alike(path):
    with store.transaction(path) as conn:
        conn.execute("INSERT INTO vectors SELECT 'scene_new', 0, '', '', vector FROM vectors "
                     "WHERE memory_id='scene_a' AND part=0")
        conn.execute("UPDATE memories SET date='2026-09-02' WHERE id='scene_new'")


def test_duplicates_job_scans_once_per_day(tmp_path):
    tools = make(tmp_path)
    _two_alike(tools.path)
    job = duplicates.job(tools.path)
    assert job.name == "duplicates" and job.hour == 6 and not job.hourly
    early = datetime(2026, 12, 3, 5, 0, tzinfo=scheduler.BEIJING)
    assert asyncio.run(scheduler.run_due(tools.path, [job], now=early)) == []          # 没到点不跑
    now = datetime(2026, 12, 3, 7, 0, tzinfo=scheduler.BEIJING)
    assert asyncio.run(scheduler.run_due(tools.path, [job], now=now)) == ["duplicates"]
    assert scheduler.last(tools.path, "duplicates")["result"]["new_pairs"] == 1
    assert asyncio.run(scheduler.run_due(tools.path, [job], now=now)) == []            # 当天不再跑
    groups = call(tools, "memory_stats", {"view": "duplicates"})["groups"]
    assert [m["id"] for m in groups[0]["memories"]] == ["scene:scene_a", "scene:scene_new"]


def test_app_schedules_duplicates_before_link_suggest():
    from pathlib import Path
    src = (Path(__file__).parent.parent / "weimian_memory" / "app.py").read_text()
    assert src.index("dup_scan.job(settings.database)") < src.index('scheduler.Job("link_suggest"')
