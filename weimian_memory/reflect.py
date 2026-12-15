"""清单 11「回头想一遍」：后台隔一阵把很久没碰过的旧记忆拿出来，让模型对照后来的记忆想一想它现在还成不成立。

规矩（11-13 定的）：
- 只改状态，不改正文：结论只能是 keep（还成立）/ outdated（情况变了，被后来的某条取代）/ archived（一时的事，不用再自动想起）。
- 每次都留日志（reflections 表），记忆页「回头想」能看到、能一键撤回（状态改回去）。
- 开关是记忆页「模型」里的「回头想一遍」，默认停用（task-models.json 里没设或设 off 都不跑，不花钱）。
- 一次最多看 BATCH 条；收藏的、自我总入口、最近 RECENT_DAYS 天内看过的不看。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from . import memories, store
from .fields import BadRequest, Conflict

log = logging.getLogger(__name__)
BATCH = 6
RECENT_DAYS = 60          # 看过的这么多天内不再看
MIN_AGE_DAYS = 30         # 记忆日期至少这么久以前才看
LATER = 6                 # 每条附几条它之后写的、最像的记忆当对照
VERDICTS = ("keep", "outdated", "archived")

SCHEMA = """
CREATE TABLE IF NOT EXISTS reflections (
  id INTEGER PRIMARY KEY,
  memory_id TEXT NOT NULL,
  verdict TEXT NOT NULL CHECK (verdict IN ('keep','outdated','archived')),
  old_status TEXT NOT NULL,
  replaced_by TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL DEFAULT '',
  undone_at TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reflections_memory ON reflections(memory_id, at);
"""

SYSTEM = """你在帮{ai}回头看几条很久以前的记忆，判断它们现在还成不成立。每条后面附了它之后写的、内容相近的记忆当对照。
只能三选一，不能改写正文：
- keep：现在还成立，或者看不出变化（拿不准一律 keep）
- outdated：后来的某条记忆说明情况变了（比如年级、住处、在用的东西变了），必须在 replaced_by 填那条后来记忆的 id
- archived：只是一时的小事（某天的天气、一次性的安排），以后不用再自动想起；有感情分量的事不要归档
直接输出 JSON：{{"items":[{{"id":"…","verdict":"keep|outdated|archived","replaced_by":"…","reason":"一句话"}}]}}"""


def init(conn) -> None:
    conn.executescript(SCHEMA)


def _ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def pick(conn, k: int = BATCH) -> list:
    cutoff = (datetime.now(timezone(timedelta(hours=8))).date() - timedelta(days=MIN_AGE_DAYS)).isoformat()
    return conn.execute(
        "SELECT m.* FROM memories m WHERE m.kind='scene' AND m.status='active' AND m.pinned=0 AND m.favorite=0 "
        "AND COALESCE(NULLIF(m.date,''), substr(m.created_at,1,10)) <= ? "
        "AND NOT EXISTS (SELECT 1 FROM reflections r WHERE r.memory_id=m.id AND r.at >= ?) "
        "ORDER BY (SELECT max(at) FROM hits h WHERE h.memory_id=m.id) IS NOT NULL, "
        "COALESCE(NULLIF(m.date,''), substr(m.created_at,1,10)) LIMIT ?", (cutoff, _ago(RECENT_DAYS), k)).fetchall()


def later_ones(conn, index, row) -> list:
    """它之后写的、最像的几条（用库里已有的整篇向量，不调向量模型）。"""
    vec = index.vector_of(row["id"]) if index is not None else None
    if vec is None:
        return []
    scores = index.scores(vec)
    day = row["date"] or row["created_at"][:10]
    ids = [m for m, _ in sorted(scores.items(), key=lambda x: -x[1]) if m != row["id"]][:40]
    if not ids:
        return []
    rows = conn.execute(f"SELECT * FROM memories WHERE status='active' AND kind='scene' AND id IN ({','.join('?' * len(ids))}) "
                        "AND COALESCE(NULLIF(date,''), substr(created_at,1,10)) > ?", (*ids, day)).fetchall()
    return sorted(rows, key=lambda r: -scores[r["id"]])[:LATER]


def prompt(items: list[tuple]) -> str:
    lines = []
    for row, later in items:
        lines += [f"## id={row['id']}（{row['date'] or row['created_at'][:10]}）{row['title']}", row["body"][:600], "之后的相近记忆："]
        lines += [f"- id={r['id']}（{r['date'] or r['created_at'][:10]}）{r['title']}：{r['body'][:200]}" for r in later] or ["- （没有）"]
        lines.append("")
    return "\n".join(lines)


def parse(text: str) -> list[dict]:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return []
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return []
    items = data.get("items") if isinstance(data, dict) else None
    return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []


async def run(path, llm, index, *, names: dict | None = None, k: int = BATCH) -> dict:
    if not llm:
        return {"status": "off"}
    with store.transaction(path) as conn:
        init(conn)
    with store.reading(path) as conn:
        rows = pick(conn, k)
        items = [(r, later_ones(conn, index, r)) for r in rows]
    if not items:
        return {"status": "nothing"}
    ai = (names or {}).get("ai_name") or "AI"
    reply = await llm.complete("reflect", SYSTEM.format(ai=ai), prompt(items), max_tokens=2000)
    allowed = {r["id"]: {x["id"] for x in later} for r, later in items}
    counts = dict.fromkeys(VERDICTS, 0)
    seen = set()
    with store.transaction(path) as conn:
        for x in parse(reply.text):
            mid = str(x.get("id") or "").split(":", 1)[-1]
            verdict = x.get("verdict")
            if mid not in allowed or mid in seen or verdict not in VERDICTS:
                continue
            target = str(x.get("replaced_by") or "").split(":", 1)[-1]
            if verdict == "outdated" and target not in allowed[mid]:
                verdict = "keep"                      # 没指出是哪条后来的取代了它，就不算过时
            seen.add(mid)
            row = conn.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
            if row["status"] != "active":
                continue
            reason = str(x.get("reason") or "")[:300]
            conn.execute("INSERT INTO reflections (memory_id, verdict, old_status, replaced_by, reason, model, at) "
                         "VALUES (?,?,?,?,?,?,?)", (mid, verdict, row["status"], target if verdict == "outdated" else "",
                                                    reason, getattr(llm, "model", ""), store.now()))
            if verdict != "keep":
                changes = {"status": verdict, **({"replaced_by": target} if verdict == "outdated" else {})}
                memories.update(conn, mid, changes, reason="回头想一遍：" + (reason or verdict), actor="reflect")
                if verdict == "outdated":
                    memories.link(conn, target, mid, "updates", "回头想一遍：新版替代旧版", "reflect")
            counts[verdict] += 1
        for r, _ in items:                            # 模型没回的也记一笔 keep，免得天天看同一批
            if r["id"] not in seen:
                conn.execute("INSERT INTO reflections (memory_id, verdict, old_status, reason, model, at) "
                             "VALUES (?,?,?,?,?,?)", (r["id"], "keep", r["status"], "模型没给结论，按还成立算",
                                                      getattr(llm, "model", ""), store.now()))
    return {"status": "ok", "looked": len(items), **counts}


def listing(path, limit: int = 50) -> list[dict]:
    with store.transaction(path) as conn:
        init(conn)
        rows = conn.execute("SELECT r.*, m.title, m.status AS now_status FROM reflections r JOIN memories m ON m.id=r.memory_id "
                            "WHERE r.verdict!='keep' ORDER BY r.id DESC LIMIT ?", (limit,)).fetchall()
        kept = conn.execute("SELECT count(*) FROM reflections WHERE verdict='keep'").fetchone()[0]
    return {"items": [dict(r) for r in rows], "kept": kept}


def undo(path, reflection_id) -> dict:
    """撤回一次：状态改回去（只在它现在还是当时改成的状态时）。"""
    if not isinstance(reflection_id, int) or isinstance(reflection_id, bool):
        raise BadRequest("id 要是数字")
    with store.transaction(path) as conn:
        init(conn)
        r = conn.execute("SELECT * FROM reflections WHERE id=?", (reflection_id,)).fetchone()
        if r is None or r["verdict"] == "keep":
            raise BadRequest("没有这条可撤回的")
        if r["undone_at"]:
            raise Conflict("已经撤回过了")
        row = conn.execute("SELECT * FROM memories WHERE id=?", (r["memory_id"],)).fetchone()
        if row["status"] != r["verdict"]:
            raise Conflict("这条后来又被改过状态，没动；去详情页手动改")
        memories.update(conn, row["id"], {"status": r["old_status"], "replaced_by": None},
                        reason="撤回「回头想一遍」", actor="page")
        conn.execute("UPDATE reflections SET undone_at=? WHERE id=?", (store.now(), reflection_id))
    return {"id": row["id"], "status": r["old_status"]}
