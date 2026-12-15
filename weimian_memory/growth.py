"""清单 13「成长轨迹」：按月看两个人一路怎么走过来的。只读、不调模型。

每个月：写下几条记忆、最多的几种情绪、收藏的、线索走了几步；再加三份认知（portrait_history）这个月改了哪些（改的原因）。
阿澈用 memory_stats(view=growth)；她在记忆页「日期线 → 成长」看。
"""
from __future__ import annotations

import json
from collections import Counter

from . import store

DAY = "COALESCE(NULLIF(m.date,''), substr(m.created_at,1,10))"


def months(path, *, limit: int = 12, month_from: str | None = None, month_to: str | None = None) -> dict:
    out: dict[str, dict] = {}
    with store.reading(path) as conn:
        for r in conn.execute(f"SELECT m.id, m.title, m.moods, m.favorite, substr({DAY},1,7) AS mo FROM memories m "
                              "WHERE m.kind='scene' AND m.status IN ('active','outdated') AND m.pinned=0"):
            if not r["mo"] or len(r["mo"]) != 7:
                continue
            m = out.setdefault(r["mo"], {"month": r["mo"], "memories": 0, "moods": Counter(), "favorites": [], "threads": 0, "changes": []})
            m["memories"] += 1
            m["moods"].update(json.loads(r["moods"]))
            if r["favorite"]:
                m["favorites"].append({"id": "scene:" + r["id"], "title": r["title"]})
        try:
            for mo, n in conn.execute("SELECT substr(date,1,7), count(*) FROM thread_entries WHERE date!='' GROUP BY 1"):
                if mo in out:
                    out[mo]["threads"] = n
        except Exception:
            pass
        try:
            for r in conn.execute("SELECT scope, reason, actor, at FROM portrait_history ORDER BY id"):
                local = store.epoch(r["at"])
                from datetime import datetime, timedelta, timezone
                mo = datetime.fromtimestamp(local, timezone(timedelta(hours=8))).strftime("%Y-%m") if local else r["at"][:7]
                if mo in out and r["actor"] != "import":
                    out[mo]["changes"].append({"scope": r["scope"], "reason": r["reason"][:120]})
        except Exception:
            pass
    keys = sorted(k for k in out if (not month_from or k >= month_from) and (not month_to or k <= month_to))
    picked = keys[-limit:]
    items = []
    for k in picked:
        m = out[k]
        items.append({"month": k, "memories": m["memories"], "moods": [w for w, _ in m["moods"].most_common(5)],
                      "favorites": m["favorites"][:5], "thread_steps": m["threads"], "portrait_changes": m["changes"][-5:]})
    return {"items": items, "months_total": len(keys),
            "note": "按月：写下几条、最多的情绪、收藏的、线索走了几步、认知改了什么。具体哪件事再搜或 read"}
