"""/weimian/usage：某天（北京时间）的 token 用量。输出结构是和 Home 用量页的对接约定（interfaces.md 2.3）。
输出结构和汇总算法沿用原后端的用量统计，Home 用量页不改代码就能接上；数据来源换成了本服务的 model_calls 表。

从 model_calls 表汇总，按当天总计、用途、模型、小时分组，另给最近 14 天趋势和当天最大的 10 次调用：
- 只算成功的调用（status=200）；失败的调用也记了行，但不算进去。
- purpose：Home 的分类（chat/autonomy/plan/…）原样；记忆服务自己的后台调用（memory_organize、memory_portrait、
  memory_anti_retreat 等 memory_ 开头的）合成 memory_background（沿用原后端的分类，Home 用量页只认这几个名字）。
- label 是模型公开名（models.json 的 name），host 是中转站主机名；不出现密钥、会话 ID、正文。
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date as calendar_date
from datetime import datetime, timedelta, timezone

from .. import store

TZ = timezone(timedelta(hours=8))
TREND_DAYS = 14
TOP_CALLS = 10
HOME_PURPOSES = {"chat", "autonomy", "plan", "code_assistant", "vision", "test", "group_chat", "memory_generation",
                 "memory_background", "other"}


def purpose_of(raw: str) -> str:
    if raw in HOME_PURPOSES:
        return raw
    return "memory_background" if raw.startswith("memory_") else raw


def valid_day(day: str) -> bool:
    try:
        return calendar_date.fromisoformat(day).isoformat() == day
    except ValueError:
        return False


def today() -> str:
    return datetime.now(TZ).date().isoformat()


def _bucket():
    return {"calls": 0, "input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "latency_ms": 0, "latency_calls": 0}


def _add(bucket, uncached, read, write, output, latency):
    bucket["calls"] += 1
    bucket["input"] += uncached
    bucket["cache_read"] += read
    bucket["cache_write"] += write
    bucket["output"] += output
    if isinstance(latency, (int, float)):
        bucket["latency_ms"] += latency
        bucket["latency_calls"] += 1


def _finish(bucket):
    total_in = bucket["input"] + bucket["cache_read"] + bucket["cache_write"]
    latency_calls = bucket.pop("latency_calls")
    latency = bucket.pop("latency_ms")
    return {**bucket, "total_input": total_in,
            "cache_hit": round(bucket["cache_read"] / total_in, 3) if total_in else None,
            "avg_latency_ms": round(latency / latency_calls) if latency_calls else None}


def summarize(path, day: str) -> dict:
    target = calendar_date.fromisoformat(day)
    trend_start = target - timedelta(days=TREND_DAYS - 1)
    with store.reading(path) as conn:
        first = conn.execute("SELECT min(day) FROM model_calls WHERE status=200").fetchone()[0]
        rows = conn.execute(
            "SELECT at, purpose, model, host, input_tokens, cache_read_tokens, cache_write_tokens, output_tokens, ms "
            "FROM model_calls WHERE status=200 AND day BETWEEN ? AND ? ORDER BY at, id",
            (trend_start.isoformat(), target.isoformat())).fetchall()
    total = _bucket()
    purposes = defaultdict(_bucket)
    models = defaultdict(_bucket)
    hours = defaultdict(_bucket)
    trend = defaultdict(_bucket)
    top = []
    for r in rows:
        when = datetime.fromisoformat(r["at"]).astimezone(TZ)
        uncached, read, write, output, latency = (r["input_tokens"], r["cache_read_tokens"], r["cache_write_tokens"],
                                                  r["output_tokens"], r["ms"])
        _add(trend[when.date().isoformat()], uncached, read, write, output, latency)
        if when.date() != target:
            continue
        purpose = purpose_of(str(r["purpose"]))
        model = (str(r["model"] or "?"), str(r["host"] or ""))
        for bucket in (total, purposes[purpose], models[model], hours[when.hour]):
            _add(bucket, uncached, read, write, output, latency)
        top.append({"at": int(when.timestamp()), "purpose": purpose, "label": model[0], "host": model[1],
                    "total_input": uncached + read + write, "cache_read": read, "output": output,
                    "latency_ms": latency if isinstance(latency, (int, float)) else None})
    top.sort(key=lambda x: x["total_input"], reverse=True)

    def day_of(n: int) -> str:
        return (trend_start + timedelta(days=n)).isoformat()
    return {
        "day": target.isoformat(),
        "since": first,
        "total": _finish(total),
        "purposes": sorted(({"purpose": k, **_finish(v)} for k, v in purposes.items()), key=lambda x: -x["total_input"]),
        "models": sorted(({"label": k[0], "host": k[1], **_finish(v)} for k, v in models.items()),
                         key=lambda x: -x["total_input"]),
        "hours": [{"hour": h, **_finish(hours[h])} for h in range(24) if h in hours],
        "trend": [{"day": day_of(n), **_finish(trend[day_of(n)])} for n in range(TREND_DAYS)],
        "top_calls": top[:TOP_CALLS],
    }
