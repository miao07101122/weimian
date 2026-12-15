"""/weimian/usage：按天汇总 token 用量，结构和算法沿用原后端（见 web/usage.py），数据是自己编的一组。"""
from datetime import datetime, timedelta, timezone

from weimian_memory import usage
from weimian_memory.web.usage import summarize
from tests.memory_page_demo import TOKEN, client

TZ = timezone(timedelta(hours=8))
BUCKET = {"calls", "input", "cache_read", "cache_write", "output", "total_input", "cache_hit", "avg_latency_ms"}
TOP = {"at", "purpose", "label", "host", "total_input", "cache_read", "output", "latency_ms"}


def at(day, hour):
    return datetime.fromisoformat(f"{day}T{hour:02d}:30:00").replace(tzinfo=TZ).astimezone(timezone.utc)


def write(path, rows):
    usage.init(path)
    for day, hour, purpose, label, host, u, ms, status in rows:
        usage.record(path, purpose=purpose, session="window-secret-123", model=label, host=host, usage=u, ms=ms, status=status,
                     at=at(day, hour))


ROWS = [  # 11-20 三条成功调用 + 一条失败（不算），11-19 一条（只进趋势）
    ("2026-11-20", 8, "chat", "m1", "a.example", {"input": 200, "cache_read": 600, "output": 40}, 1500, 200),
    ("2026-11-20", 8, "chat", "m1", "a.example", {"input": 1000, "cache_write": 1000, "output": 20}, 2500, 200),
    ("2026-11-20", 22, "plan", "m2", "b.example", {"input": 50, "cache_read": 150, "output": 10}, 2000, 200),
    ("2026-11-19", 23, "autonomy", "m2", "b.example", {"input": 5, "output": 2}, 50, 200),
    ("2026-11-20", 9, "chat", "m1", "a.example", None, 20, 500),
]


def test_summary_buckets_and_structure(tmp_path):
    db = tmp_path / "m.sqlite3"
    write(db, ROWS)
    s = summarize(db, "2026-11-20")
    assert set(s) == {"day", "since", "total", "purposes", "models", "hours", "trend", "top_calls"}
    assert s["day"] == "2026-11-20" and s["since"] == "2026-11-19"
    assert s["total"] == {"calls": 3, "input": 1250, "cache_read": 750, "cache_write": 1000, "output": 70,
                          "total_input": 3000, "cache_hit": 0.25, "avg_latency_ms": 2000}
    assert [p["purpose"] for p in s["purposes"]] == ["chat", "plan"]
    assert s["purposes"][0]["cache_hit"] == 0.214 and s["purposes"][1]["cache_hit"] == 0.75
    assert [(m["label"], m["host"], m["calls"]) for m in s["models"]] == [("m1", "a.example", 2), ("m2", "b.example", 1)]
    assert [h["hour"] for h in s["hours"]] == [8, 22]
    assert [c["total_input"] for c in s["top_calls"]] == [2000, 800, 200]
    assert [(t["day"], t["calls"]) for t in s["trend"] if t["calls"]] == [("2026-11-19", 1), ("2026-11-20", 3)]
    assert len(s["trend"]) == 14 and s["trend"][-1]["day"] == "2026-11-20"
    for bucket in [s["total"], *s["purposes"], *s["models"], *s["hours"], *s["trend"]]:
        assert BUCKET <= set(bucket)
    assert set(s["purposes"][0]) == BUCKET | {"purpose"} and set(s["models"][0]) == BUCKET | {"label", "host"}
    assert set(s["hours"][0]) == BUCKET | {"hour"} and set(s["trend"][0]) == BUCKET | {"day"}
    assert set(s["top_calls"][0]) == TOP
    assert s["top_calls"][0]["at"] == int(at("2026-11-20", 8).timestamp())
    assert "window-secret-123" not in str(s)      # 不出现会话 ID


def test_memory_service_background_calls_count_as_memory_background(tmp_path):
    """Home 用量页只认沿用原后端的那几个 purpose：记忆服务自己的后台调用（memory_ 开头）都算"记忆后台"。"""
    db = tmp_path / "m.sqlite3"
    write(db, [("2026-10-29", 4, p, "zz", "b.example", {"input": 10}, 100, 200)
               for p in ("memory_organize", "memory_portrait", "memory_threads", "memory_anti_retreat")]
          + [("2026-10-29", 21, "memory_generation", "zz", "b.example", {"input": 5}, 100, 200)])
    s = summarize(db, "2026-10-29")
    assert {p["purpose"]: p["calls"] for p in s["purposes"]} == {"memory_background": 4, "memory_generation": 1}


def test_empty_day(tmp_path):
    db = tmp_path / "m.sqlite3"
    usage.init(db)
    s = summarize(db, "2026-10-29")
    assert s["since"] is None and s["total"]["calls"] == 0 and s["total"]["cache_hit"] is None
    assert s["total"]["avg_latency_ms"] is None and s["top_calls"] == [] and s["hours"] == [] and len(s["trend"]) == 14


def test_usage_endpoint_auth_and_validation(tmp_path):
    c, db = client(tmp_path)
    write(db, ROWS)
    auth = {"Authorization": f"Bearer {TOKEN}"}
    with c:
        assert c.get("/weimian/usage?day=2026-11-20").status_code == 401
        assert c.get("/weimian/usage?day=2026-11-20", headers={"Authorization": "Bearer nope"}).status_code == 401
        assert c.get("/weimian/usage?day=2026-13-01", headers=auth).status_code == 400
        assert c.get("/weimian/usage?day=20261120", headers=auth).status_code == 400
        assert c.get("/weimian/usage?day=2026-11-20", headers=auth).json()["total"]["calls"] == 3
        today = c.get("/weimian/usage", headers=auth).json()
        assert today["day"] == datetime.now(TZ).date().isoformat()
