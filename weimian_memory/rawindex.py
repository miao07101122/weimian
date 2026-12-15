"""原话检索：给 raw_messages 建关键词索引（中文两字一组，和 memory_terms 一样，不用向量、不花钱）。

- raw_terms（FTS5，rowid = raw_messages.id）：text 列是切好的原话，dates 列是这句话的日期记号
  （d20261104 / m202611 / y2026，按北京时间），她问「11 月 4 号聊了啥」「上周三」能对上。
- 存原话时顺手建（archive.record）；别的写入口（导入、Home 补录）漏掉的，搜索前 sync() 补上。
  第一次全量建：python -m weimian_memory.rawindex --db 库路径（6 万多条约 1 分钟，见 main）。
- search()：命中的原话带前后各 CONTEXT 句（同一会话、按时间），相邻的命中并成一段；
  每段标出里面的原话属于哪条记忆（evidence 表；已写成 Scene 的 Event 指向 Scene）。
只给主动搜索用；自动召回不接（要先跑 47 题对照）。
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import store, when
from .text import FILLER, fts_text, tokens

BEIJING = timezone(timedelta(hours=8))
SCHEMA = "CREATE VIRTUAL TABLE IF NOT EXISTS raw_terms USING fts5(text, dates);"
GAP = 30 * 60          # 前后句只取 30 分钟内的（和整理切段一样）
CONTEXT = 2            # 命中句前后各带几句
LINE_CHARS = 300       # 每句最多给多少字（贴的长文截断）
POOL = 300             # FTS 先取这么多，再按覆盖的词数重排
MAX_DAYS = 62          # 话里的日子跨度超过这么多天就不按日期找（"去年"太宽）
GROUP_LINES = 12       # 相邻命中并成一段，一段最多这么多句（只问日子时一天的话会连成一大片）
# 自由活动的后台输出（JSON 动作、工具调用、唤醒提示）不是聊天，不当命中也不当前后句
NOISE = re.compile(r'^\s*(?:```json|\{\s*"(?:action|thought)"|<tool_call>|现在是 \d{4}-\d{2}-\d{2}T\d{2}:\d{2}.{0,12}本次)')
SKIP = ("coalesce(json_extract(r.extra,'$.superseded'),0)!=1 "
        "AND coalesce(json_extract(r.extra,'$.weimian_wake_stub'),0)!=1")


def date_terms(ts: float) -> str:
    d = datetime.fromtimestamp(ts, BEIJING)
    return f"d{d:%Y%m%d} m{d:%Y%m} y{d:%Y}"


def index_rows(conn: sqlite3.Connection, rows) -> int:
    """rows: (id, text, ts)。已经有的先删再写（同一 id 重建不会重复）。"""
    data = [(r[0], fts_text(r[1] or ""), date_terms(r[2])) for r in rows]
    conn.executemany("DELETE FROM raw_terms WHERE rowid=?", [(d[0],) for d in data])
    conn.executemany("INSERT INTO raw_terms (rowid, text, dates) VALUES (?,?,?)", data)
    return len(data)


def index_ids(conn: sqlite3.Connection, ids) -> int:
    ids = [i for i in ids if i]
    if not ids:
        return 0
    rows = conn.execute(f"SELECT id, text, ts FROM raw_messages WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
    return index_rows(conn, rows)


def sync(path, batch: int = 2000, limit: int | None = None) -> int:
    """把比索引里最大 id 还新的原话补进去（导入、Home 补录这些不经过 archive 的写入口）。
    一批一个事务，不长时间占写锁；没有新的就只读一次，不拿写锁。返回补了几条。"""
    done = 0
    newer = ("SELECT r.id, r.text, r.ts FROM raw_messages r WHERE r.id > "
             "(SELECT coalesce(max(rowid), 0) FROM raw_terms) ORDER BY r.id LIMIT ?")
    while limit is None or done < limit:
        with store.reading(path) as conn:
            if not conn.execute(newer, (1,)).fetchone():
                break
        with store.transaction(path) as conn:
            rows = conn.execute(newer, (batch,)).fetchall()
            if not rows:
                break
            done += index_rows(conn, rows)
    return done


# ---------- 查 ----------

def _day_terms(spans: list[tuple[str, date, date]]) -> list[str]:
    out = []
    for _, a, b in spans:
        if (b - a).days > MAX_DAYS:
            continue
        if a.day == 1 and (b + timedelta(days=1)).day == 1 and a.month == b.month:
            out.append(f"m{a:%Y%m}")
            continue
        d = a
        while d <= b:
            out.append(f"d{d:%Y%m%d}")
            d += timedelta(days=1)
    return list(dict.fromkeys(out))


def _quote(words) -> str:
    return " OR ".join('"' + w.replace('"', '""') + '"' for w in words)


def parse(query: str, today: date | None = None) -> tuple[list[str], list[str]]:
    """问题 → (要找的词, 日期记号)。日子说法（11 月 4 号、上周三）换成日期记号，口头语去掉。"""
    today = today or date.fromisoformat(store.today())
    spans = when.spans(query, today)
    rest = query
    for word, _, _ in spans:
        rest = rest.replace(word, " ")
    for word in FILLER + ["聊了", "说了", "说过", "提过", "那天", "时候"]:
        rest = rest.replace(word, " ")
    return tokens(rest), _day_terms(spans)


def _hits(conn, words: list[str], days: list[str], sessions: list[str] | None,
          span: tuple[float, float] | None = None) -> list[tuple[int, float, int]]:
    """返回 [(raw_id, ts, 覆盖了几个词)]，按覆盖数、时间新旧排。"""
    if not words and not days:
        return []
    parts = []
    if words:
        parts.append("{text} : (" + _quote(words) + ")")
    if days:
        parts.append("{dates} : (" + _quote(days) + ")")
    match = " AND ".join(parts)
    where, params = "", [match]
    if sessions:
        where = f" AND r.session IN ({','.join('?' * len(sessions))})"
        params += sessions
    if span:
        where += " AND r.ts >= ? AND r.ts < ?"
        params += list(span)
    rows = conn.execute(f"SELECT r.id, r.ts, t.text, r.text AS said FROM raw_terms t JOIN raw_messages r ON r.id=t.rowid "
                        f"WHERE raw_terms MATCH ? AND {SKIP}{where} ORDER BY bm25(raw_terms, 1.0, 0.0) LIMIT {POOL}",
                        params).fetchall()
    rows = [r for r in rows if not NOISE.match(r["said"])]
    if not words:                      # 只问了日子：那天的话按时间给
        return sorted(((r[0], r[1], 0) for r in rows), key=lambda x: x[1])
    need = min(len(words), max(1, (len(words) + 1) // 2))   # 至少覆盖一半的词（两个字的问题全要）
    out = []
    for raw_id, ts, text, _ in rows:
        have = set(text.split())
        n = sum(w in have for w in words)
        if n >= need:
            out.append((raw_id, ts, n))
    out.sort(key=lambda x: (-x[2], -x[1]))
    return out


def _window(conn, raw_id: int, n: int) -> list[sqlite3.Row]:
    row = conn.execute("SELECT session, ts FROM raw_messages WHERE id=?", (raw_id,)).fetchone()
    cols = "r.id, r.session, r.role, r.text, r.at, r.ts"
    # 多取几句，把后台输出滤掉后再截；前后句只算同一会话、30 分钟内的（隔太久就不是一段对话了）
    before = conn.execute(f"SELECT {cols} FROM raw_messages r WHERE r.session=? AND (r.ts<? OR (r.ts=? AND r.id<?)) "
                          f"AND r.ts>=? AND {SKIP} ORDER BY r.ts DESC, r.id DESC LIMIT ?",
                          (row["session"], row["ts"], row["ts"], raw_id, row["ts"] - GAP, n * 4)).fetchall()
    after = conn.execute(f"SELECT {cols} FROM raw_messages r WHERE r.session=? AND (r.ts>? OR (r.ts=? AND r.id>?)) "
                         f"AND r.ts<=? AND {SKIP} ORDER BY r.ts, r.id LIMIT ?",
                         (row["session"], row["ts"], row["ts"], raw_id, row["ts"] + GAP, n * 4)).fetchall()
    me = conn.execute(f"SELECT {cols} FROM raw_messages r WHERE r.id=?", (raw_id,)).fetchone()
    before = [r for r in before if not NOISE.match(r["text"])][:n]
    after = [r for r in after if not NOISE.match(r["text"])][:n]
    return list(reversed(before)) + [me] + after


def owners(conn, raw_ids: list[int]) -> dict[int, list[dict]]:
    """原话属于哪条记忆：evidence 表（11-22 起原话证据都挂在 Scene 上）；只给还在用的（不给归档的）。"""
    if not raw_ids:
        return {}
    rows = conn.execute(
        f"SELECT e.raw_id, m.id, m.kind, m.title, m.status FROM evidence e JOIN memories m ON m.id=e.memory_id "
        f"WHERE e.active=1 AND m.kind='scene' AND e.raw_id IN ({','.join('?' * len(raw_ids))})", raw_ids).fetchall()
    out: dict[int, list[dict]] = {}
    for r in rows:
        mid, kind, title, status = r["id"], r["kind"], r["title"], r["status"]
        if status not in ("active", "outdated"):
            continue
        item = {"id": f"{kind}:{mid}", "title": title}
        have = out.setdefault(r["raw_id"], [])
        if item not in have:
            have.append(item)
    return out


def _span(date_from: str | None, date_to: str | None) -> tuple[float, float] | None:
    """search 的 date_from/date_to（YYYY-MM-DD 或 YYYY-MM，北京时间）→ UTC 秒区间。"""
    if not date_from and not date_to:
        return None

    def start(day: str) -> float:
        d = date.fromisoformat(day if len(day) == 10 else day + "-01")
        return datetime(d.year, d.month, d.day, tzinfo=BEIJING).timestamp()

    def end(day: str) -> float:
        if len(day) == 10:
            return start(day) + 86400
        y, m = map(int, day.split("-"))
        return start(f"{y + m // 12:04d}-{m % 12 + 1:02d}")
    return (start(date_from) if date_from else 0.0, end(date_to) if date_to else 1e12)


def _local(ts: float) -> str:
    return f"{datetime.fromtimestamp(ts, BEIJING):%Y-%m-%d %H:%M}"


def search(path, query: str, *, k: int = 5, context: int = CONTEXT, sessions: list[str] | None = None,
           names: dict | None = None, today: date | None = None, date_from: str | None = None,
           date_to: str | None = None) -> dict:
    """主动搜索的「原话」一路。返回 {"items": [段], "found": 命中几句}；每段是同一会话的连续几句。"""
    names = names or {}
    words, days = parse(query, today)
    with store.reading(path) as conn:
        try:
            hits = _hits(conn, words, days, sessions, _span(date_from, date_to))
        except sqlite3.OperationalError:    # 旧库还没建表
            return {"items": [], "found": 0, "note": "原话索引还没建"}
        groups: list[dict] = []
        for raw_id, ts, n in hits:
            if len(groups) >= k:
                break
            if any(raw_id in g["ids"] for g in groups):
                if not any(raw_id in g["hit"] for g in groups):
                    next(g for g in groups if raw_id in g["ids"])["hit"].add(raw_id)
                continue
            lines = _window(conn, raw_id, context)
            ids = [r["id"] for r in lines]
            near = next((g for g in groups if g["session"] == lines[0]["session"] and set(ids) & g["ids"]
                         and len(g["ids"] | set(ids)) <= GROUP_LINES), None)
            if near:                       # 和已有那段挨着：并成一段
                for r in lines:
                    if r["id"] not in near["ids"]:
                        near["rows"].append(r)
                        near["ids"].add(r["id"])
                near["rows"].sort(key=lambda r: (r["ts"], r["id"]))
                near["hit"].add(raw_id)
                continue
            groups.append({"session": lines[0]["session"], "rows": lines, "ids": set(ids), "hit": {raw_id},
                           "score": n})
        belong = owners(conn, [i for g in groups for i in g["ids"]])
    who = {"user": names.get("user_name") or "她", "assistant": names.get("ai_name") or "你"}
    items = []
    for g in groups:
        mems: list[dict] = []
        for r in g["rows"]:
            for m in belong.get(r["id"], []):
                if m not in mems:
                    mems.append(m)
        items.append({
            "session": g["session"], "from": _local(g["rows"][0]["ts"]), "to": _local(g["rows"][-1]["ts"]),
            "lines": [{"raw_id": r["id"], "speaker": who.get(r["role"], r["role"]), "at": _local(r["ts"]),
                       "text": r["text"][:LINE_CHARS] + ("…" if len(r["text"]) > LINE_CHARS else ""),
                       **({"hit": True} if r["id"] in g["hit"] else {})} for r in g["rows"]],
            "memories": mems or "这几句还没整理进记忆"})
    out = {"items": items, "found": len(hits)}
    if days and not words and len(hits) > sum(len(g["hit"]) for g in groups):
        out["note"] = "那几天的话很多，这里只给了开头几段；要看全部用 read_chat_history 按时间翻"
    if days:
        out["dates"] = days[:3] + (["…"] if len(days) > 3 else [])
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="给原话建关键词索引（只补没建的；--rebuild 全部重建）")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--memories", action="store_true", help="顺便把记忆的关键词索引也重建（写进日期记号）")
    args = parser.parse_args(argv)
    store.init(args.db)
    started = time.monotonic()
    if args.rebuild:
        with store.transaction(args.db) as conn:
            conn.execute("DELETE FROM raw_terms")
    n = sync(args.db)
    out = {"indexed": n, "seconds": round(time.monotonic() - started, 1)}
    if args.memories:
        from . import memories
        with store.transaction(args.db) as conn:
            ids = [r[0] for r in conn.execute("SELECT id FROM memories")]
            for mid in ids:
                memories.reindex(conn, mid)
        out["memories"] = len(ids)
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
