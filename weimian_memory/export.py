"""清单 15「导出/导入」：只在记忆页用，不给工具。

导出：所有 Scene（有效/过时/归档，不含旧 Event 行和向量）连同关联、线索、原话证据、收藏标记，一个 JSON。
导入：只加库里没有的（按 ID），已有的一条不动（不覆盖、不删）；先 dry_run 看会加几条，再真导。
导入的记忆排队补算向量（后台向量模型，配置的 embedding 接口，不是对话模型）。
"""
from __future__ import annotations

import json

from . import memories, store, vectors
from .fields import BadRequest

FORMAT = "weimian-memory-export"
VERSION = 1
COLUMNS = ("id", "status", "title", "body", "date", "moods", "cues", "replaced_by", "favorite", "origin", "extra",
           "created_at", "updated_at")


def dump(path) -> dict:
    with store.reading(path) as conn:
        rows = conn.execute("SELECT * FROM memories WHERE kind='scene' ORDER BY id").fetchall()
        ids = {r["id"] for r in rows}
        items = []
        for r in rows:
            item = {k: r[k] for k in COLUMNS}
            item["moods"], item["cues"], item["extra"] = json.loads(r["moods"]), json.loads(r["cues"]), json.loads(r["extra"])
            item["pinned"] = bool(r["pinned"])
            item["evidence"] = [dict(e) for e in conn.execute(
                "SELECT role, text, at, ts, session, message_id FROM evidence WHERE memory_id=? AND active=1 ORDER BY ts", (r["id"],))]
            items.append(item)
        relations = [dict(x) for x in conn.execute("SELECT a, b, type, note FROM relations") if x["a"] in ids and x["b"] in ids]
        threads = [dict(x) for x in conn.execute(
            "SELECT t.name, e.memory_id, e.date, e.note FROM thread_entries e JOIN threads t ON t.id=e.thread_id")]
    return {"format": FORMAT, "version": VERSION, "exported_at": store.now(), "memories": items,
            "relations": relations, "threads": threads}


def load(path, data, *, dry_run: bool = True, actor: str = "page") -> dict:
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("memories"), list):
        raise BadRequest("不是记忆页导出的文件")
    if data.get("version") != VERSION:
        raise BadRequest("导出文件版本不认识")
    with store.reading(path) as conn:
        have = {r[0] for r in conn.execute("SELECT id FROM memories")}
    new, bad = [], 0
    for m in data["memories"]:
        if not isinstance(m, dict) or not isinstance(m.get("id"), str) or not isinstance(m.get("body"), str) \
                or not m["body"].strip() or m.get("status") not in ("active", "outdated", "archived"):
            bad += 1
            continue
        if m["id"] not in have and not m.get("pinned"):
            new.append(m)
    out = {"total": len(data["memories"]), "new": len(new), "already": len(data["memories"]) - len(new) - bad, "bad": bad}
    if dry_run or not new:
        return {**out, "dry_run": dry_run}
    ids = {m["id"] for m in new}
    from . import threads as th
    th.ensure(path)
    with store.transaction(path) as conn:
        for m in new:
            memories.insert_scene(conn, m["id"], title=str(m.get("title") or m["body"][:40])[:200], body=m["body"],
                                  date=str(m.get("date") or ""), moods=[str(x) for x in m.get("moods") or []][:50],
                                  cues=[str(x) for x in m.get("cues") or []][:8], milestone="", importance=None,
                                  source_event_id=None, origin="import", actor=actor,
                                  extra={**(m.get("extra") if isinstance(m.get("extra"), dict) else {}), "imported_from_export": True})
            conn.execute("UPDATE memories SET status=?, favorite=? WHERE id=?",
                         (m["status"], int(bool(m.get("favorite"))), m["id"]))
            for n, e in enumerate(m.get("evidence") or []):
                if isinstance(e, dict) and isinstance(e.get("text"), str):
                    conn.execute("INSERT OR IGNORE INTO evidence (id, memory_id, role, text, at, ts, session, message_id, raw_id, active) "
                                 "VALUES (?,?,?,?,?,?,?,?,NULL,1)", (f"imp:{m['id']}:{n}", m["id"], str(e.get("role") or ""),
                                                                    e["text"], str(e.get("at") or ""), e.get("ts"),
                                                                    str(e.get("session") or ""), str(e.get("message_id") or "")))
            memories.reindex(conn, m["id"])
            vectors.queue(conn, m["id"])
        all_ids = have | ids
        for m in new:
            if m.get("replaced_by") in all_ids:
                conn.execute("UPDATE memories SET replaced_by=? WHERE id=?", (m["replaced_by"], m["id"]))
        for r in data.get("relations") or []:
            if isinstance(r, dict) and (r.get("a") in ids or r.get("b") in ids) and r.get("a") in all_ids and r.get("b") in all_ids:
                memories.link(conn, r["a"], r["b"], str(r.get("type") or "related"), str(r.get("note") or ""), actor)
        for t in data.get("threads") or []:
            if isinstance(t, dict) and t.get("memory_id") in ids and isinstance(t.get("name"), str):
                th.attach(conn, t["memory_id"], [{"name": t["name"], "note": str(t.get("note") or "")}], origin=actor)
    return {**out, "dry_run": False, "imported": len(new)}
