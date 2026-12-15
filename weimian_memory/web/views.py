"""记忆页的其他几页要读的：日期线、待处理的记忆稿、整理失败的段、可能重复、从没被想起。只读。"""
from __future__ import annotations

import json
import os
import re
from datetime import date as calendar_date

from .. import duplicates as dup, organize, scheduler, store
from ..fields import BadRequest
from ..sessions import AUTONOMY
from .data import DAY, UNUSED, cards, decode, encode, marks, table_exists

MONTH = re.compile(r"^\d{4}-\d{2}$")


def timeline(path, month: str | None = None, kind: str = "") -> dict:
    """按月翻：这个月每天一页，页里按记忆日期排（有效和已过时的；写成 Scene 的 Event 不重复）。"""
    if month and not MONTH.match(month):
        raise BadRequest("month 格式是 YYYY-MM")
    where = ["m.kind='scene'", "m.status IN ('active','outdated')"]     # 11-22 起只有 Scene
    params: list = []
    kind = ""
    clause = " AND ".join(where)
    with store.reading(path) as conn:
        months = [{"month": r[0], "count": r[1]} for r in conn.execute(
            f"SELECT substr({DAY},1,7) AS mo, count(*) FROM memories m WHERE {clause} GROUP BY mo HAVING mo GLOB "
            f"'[0-9][0-9][0-9][0-9]-[0-9][0-9]' ORDER BY mo", params)]
        names = [m["month"] for m in months]
        month = month or (names[-1] if names else None)
        days: list[dict] = []
        if month:
            rows = conn.execute(f"SELECT m.*, {DAY} AS d FROM memories m WHERE {clause} AND substr({DAY},1,7)=? "
                                f"ORDER BY d, m.created_at, m.id", (*params, month)).fetchall()
            for item, row in zip(cards(conn, rows, 70), rows):
                if not days or days[-1]["day"] != row["d"][:10]:
                    days.append({"day": row["d"][:10], "items": []})
                days[-1]["items"].append(item)
    i = names.index(month) if month in names else -1
    before = [n for n in names if month and n < month]
    after = [n for n in names if month and n > month]
    return {"month": month, "months": months, "days": days, "kind": kind,
            "prev": before[-1] if before else None, "next": after[0] if after else None,
            "count": months[i]["count"] if i >= 0 else 0}


DRAFT_TABS = {"pending": "status='pending'", "done": "status IN ('accepted','rewritten')", "rejected": "status='rejected'"}


def drafts_view(path, tab: str = "pending", offset: int = 0, limit: int = 20) -> dict:
    """待处理：整理写出来的记忆稿，等他检查、补情绪和感受再存；已存的、拒绝的（带原因）也能翻。"""
    from .. import drafts
    if tab not in DRAFT_TABS:
        raise BadRequest("tab 只能是 pending / done / rejected")
    with store.reading(path) as conn:
        counts = {k: conn.execute(f"SELECT count(*) FROM drafts WHERE {w}").fetchone()[0] for k, w in DRAFT_TABS.items()}
        rows = conn.execute(f"SELECT * FROM drafts WHERE {DRAFT_TABS[tab]} ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?",
                            (limit + 1, max(0, offset))).fetchall()
        items = []
        for r in rows[:limit]:
            said = drafts.said(conn, json.loads(r["raw_ids"]))
            items.append({"id": r["id"], "status": r["status"], "title": r["title"], "body": r["body"], "date": r["date"],
                          "span": [r["started_at"], r["ended_at"]], "scene_id": r["scene_id"], "reason": r["reason"],
                          "actor": r["actor"], "origin": r["origin"],
                          "evidence": [{"role": e["role"], "text": e["text"], "at": e["at"]} for e in said]})
    return {"tab": tab, "counts": counts, "items": items, "offset": offset,
            "next_offset": offset + limit if len(rows) > limit else None}


def session_name(session: str) -> str:
    mains = [s.strip() for s in os.environ.get("WEIMIAN_MAIN_SESSIONS", "").split(",") if s.strip()]
    if session == AUTONOMY:
        return "自由活动"
    if session in mains:
        return "主聊天" if len(mains) == 1 else f"主聊天 {mains.index(session) + 1}"
    if session.startswith("ayu-home-group"):
        return "群聊"
    return session[:14] + ("…" if len(session) > 14 else "")


def segment_messages(conn, row) -> list[organize.Message]:
    """失败那段的原话（和整理时切出来的一样：同一会话、首尾两句之间、不含重 roll 被替换的）。"""
    rows = conn.execute(
        "SELECT id, role, text, at, ts, session, message_id FROM raw_messages WHERE session=? AND ts BETWEEN ? AND ? "
        "AND role IN ('user','assistant') AND coalesce(json_extract(extra, '$.superseded'), 0) != 1 ORDER BY ts, id",
        (row["session"], row["first_ts"], row["last_ts"])).fetchall()
    msgs = [organize.Message(*r) for r in rows]
    start = next((i for i, m in enumerate(msgs) if m.id == row["first_raw"]), None)
    end = next((i for i, m in enumerate(msgs) if m.id == row["last_raw"]), None)
    return msgs[start:end + 1] if start is not None and end is not None and start <= end else []


def organize_view(path, running: set[str] | frozenset = frozenset()) -> dict:
    with store.reading(path) as conn:
        counts = {s: n for s, n in conn.execute("SELECT status, count(*) FROM organize_segments GROUP BY status")}
        rows = conn.execute("SELECT * FROM organize_segments WHERE status='failed' ORDER BY last_ts DESC").fetchall()
        items = []
        for r in rows:
            msgs = segment_messages(conn, r)
            items.append({"id": r["id"], "session": r["session"], "session_name": session_name(r["session"]),
                          "first_ts": r["first_ts"], "last_ts": r["last_ts"], "messages": r["messages"],
                          "error": r["error"], "attempts": r["attempts"], "model": r["model"], "at": r["at"],
                          "running": r["id"] in running, "found": bool(msgs),
                          "sample": [{"role": m.role, "text": m.text[:200], "ts": m.ts} for m in msgs[:40]]})
        drops = organize_drops(conn)
    return {"counts": counts, "items": items, "job": scheduler.last(path, "organize"), "dropped": drops}


def organize_drops(conn, limit: int = 30) -> list[dict]:
    """整理时没收的（原话太少、线索名不认识……），最近的在前；带上那几句原话，方便看是不是把真事当寒暄丢了。"""
    try:
        rows = conn.execute("SELECT d.*, s.first_ts, s.session FROM organize_drops d LEFT JOIN organize_segments s "
                            "ON s.id=d.segment ORDER BY d.id DESC LIMIT ?", (limit,)).fetchall()
    except Exception:                      # 旧库还没这张表
        return []
    out = []
    for r in rows:
        ids = json.loads(r["raw_ids"] or "[]")
        said = conn.execute(f"SELECT role, text, ts FROM raw_messages WHERE id IN ({marks(ids)}) ORDER BY ts, id",
                            ids).fetchall() if ids else []
        out.append({"segment": r["segment"], "reason": r["reason"], "title": r["title"], "note": r["note"],
                    "at": r["at"], "first_ts": r["first_ts"], "session_name": session_name(r["session"] or ""),
                    "said": [{"role": s["role"], "text": s["text"][:200], "ts": s["ts"]} for s in said[:20]]})
    return out


def duplicate_groups(path, limit: int = 20) -> dict:
    with store.reading(path) as conn:
        scanned = conn.execute("SELECT count(*) FROM duplicate_pairs").fetchone()[0]
        groups = dup.groups(conn, limit)
        ids = [c["id"].split(":", 1)[1] for g in groups for c in g["memories"]]
        rows = {r["id"]: r for r in conn.execute(f"SELECT * FROM memories WHERE id IN ({marks(ids)})", ids)} if ids else {}
        full = {c["id"]: c for c in cards(conn, list(rows.values()), 160)}
    out = []
    for g in groups:
        out.append({"score": g["score"], "center": g["center"].split(":", 1)[1], "note": g.get("note", ""),
                    "conflicts": g.get("conflicts", []),
                    "items": [full[c["id"].split(":", 1)[1]] for c in g["memories"]]})
    with store.reading(path) as conn:
        from .. import link_suggest
        links = link_suggest.open_items(conn, 20)
    return {"scanned": scanned, "groups": out, "links": links}


def unused(path, cursor: str | None = None, limit: int = 20) -> dict:
    """从没被想起的有效 Scene，从最早的开始（最久没被用上的在前）。"""
    where, params = UNUSED, []
    if cursor:
        where += f" AND ({DAY}, m.id) > (?, ?)"
        params += decode(cursor, 2)
    with store.reading(path) as conn:
        total = conn.execute(f"SELECT count(*) FROM memories m WHERE {UNUSED}").fetchone()[0]
        since = (conn.execute("SELECT min(at) FROM hits").fetchone()[0] or "")[:10]
        rows = conn.execute(f"SELECT m.*, {DAY} AS d FROM memories m WHERE {where} ORDER BY d, m.id LIMIT ?",
                            (*params, limit + 1)).fetchall()
        items = cards(conn, rows[:limit])
    out = {"items": items, "total": total, "since": since, "next_cursor": None}
    if len(rows) > limit:
        out["next_cursor"] = encode(rows[limit - 1]["d"], rows[limit - 1]["id"])
    return out


def threads_view(path, name: str = "") -> dict:
    """线索页：没给 name 列出所有线；给了就是这条线从早到晚每一步。"""
    from .. import threads
    with store.reading(path) as conn:
        listing = threads.listing(conn, limit=300)
        steps = threads.entries(conn, name) if name else []
    return {"threads": listing, "name": name, "steps": steps,
            "left": threads.backfill_left(path)}


def portraits_view(path, names: dict) -> dict:
    from .. import portraits
    with store.reading(path) as conn:
        now = portraits.get(conn)
        hist = {sc: portraits.history(conn, sc, 10) for sc in portraits.SCOPES}
        anchors = portraits.anchors(conn)
        row = conn.execute("SELECT value FROM meta WHERE key='portrait_updated_through'").fetchone()
    return {"scopes": now, "history": hist, "labels": portraits.labels(names), "anchors": anchors,
            "through": row[0] if row else ""}
