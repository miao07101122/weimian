"""记忆本身的数据库操作：按 ID 找、卡片/全文、写、改、关联、原话核对、关键词索引。

要不要先查重、用哪个向量，在 tools.py 里决定；这里不调模型。
"""
from __future__ import annotations

import json
import re
import sqlite3

from . import images, store, vectors
from .fields import BadRequest
from .text import fts_text

PREVIEW = 160
SYMMETRIC = {"echoes", "contrasts_with", "related", "conflicts"}
EDITABLE = ("title", "body", "date", "moods", "cues", "milestone", "status", "replaced_by", "quiet", "favorite", "doubt")
DOUBT_HINT = "她说这条不准确（原文没删）：{}。用的时候留个心眼，别当成定论；拿不准就问她或查原话"


def ref(row) -> str:
    return f"{row['kind']}:{row['id']}"


def resolve(conn: sqlite3.Connection, key: str | None) -> sqlite3.Row:
    """认 scene:xxx / event:xxx / 不带前缀 / 旧 legacy_id。"""
    key = (key or "").strip()
    if not key:
        raise BadRequest("id 不能为空")
    head, _, tail = key.partition(":")
    bare = tail if head in ("scene", "event") and tail else key
    row = conn.execute("SELECT * FROM memories WHERE id=?", (bare,)).fetchone()
    if row is None:
        alias = conn.execute("SELECT memory_id FROM aliases WHERE alias=?", (bare,)).fetchone()
        row = alias and conn.execute("SELECT * FROM memories WHERE id=?", (alias[0],)).fetchone()
    if not row:
        raise BadRequest(f"没有这条记忆：{key[:60]}（先搜索，用结果里的 id）")
    return row


def card(row, *, score: float | None = None, matched: list[str] | None = None, preview: int = PREVIEW,
         pictures: int = 0) -> dict:
    """pictures：这条挂了几张图（调用方批量查好传进来），有图时卡片上写"有 N 张图"。"""
    out = {"id": ref(row), "title": row["title"], "date": row["date"] or row["created_at"][:10]}
    if not row["date"]:
        out["date_note"] = "没写日期，这是存进来的日子"
    if row["status"] != "active":
        out["status"] = {"outdated": "已过时", "archived": "已归档", "superseded": "已被新版替代"}[row["status"]]
        if row["replaced_by"]:
            out["replaced_by"] = row["replaced_by"]
    for key in ("moods",):
        values = json.loads(row[key])
        if values:
            out[key] = values
    if row["milestone"]:
        out["milestone"] = row["milestone"]
    if row["favorite"]:
        out["favorite"] = True
    if row["quiet"]:
        out["quiet"] = "不主动想起（自动召回不带，搜得到）"
    if row["doubt"]:
        out["doubt"] = DOUBT_HINT.format(row["doubt"])
    if pictures:
        out["images"] = f"有 {pictures} 张图"
    if score is not None:
        out["score"] = round(score, 3)
    if matched:
        out["matched"] = matched
    if preview:
        out["preview"] = row["body"][:preview] + ("…" if len(row["body"]) > preview else "")
    return out


def full(conn: sqlite3.Connection, row) -> dict:
    out = card(row, preview=0)
    out.update(body=row["body"], cues=json.loads(row["cues"]), revision=row["revision"],
               created_at=row["created_at"], updated_at=row["updated_at"])
    if row["source_event_id"]:
        out["source_event"] = "event:" + row["source_event_id"]
    quotes = conn.execute("SELECT speaker, text, verified_raw_id FROM quotes WHERE memory_id=? ORDER BY ordinal",
                          (row["id"],)).fetchall()
    if quotes:
        out["quotes"] = [{"speaker": q[0], "text": q[1], "verified": q[2] is not None} for q in quotes]
    related = related_of(conn, row["id"])
    if related:
        out["related"] = related
    try:
        from . import threads
        trails = threads.trail(conn, row["id"], steps=6)
    except sqlite3.OperationalError:     # 线索表还没建
        trails = []
    if trails:
        out["threads"] = [{"name": t["name"], "steps": t["count"], "this_step": t["position"], "recent": t["recent"]}
                          for t in trails]
        out["threads_note"] = "整条线用 memory_threads(action=read, name=…) 看"
    pics = images.listing(conn, row["id"])
    if pics:   # 只给描述，不给图片本身
        out["images"] = pics
        out["images_note"] = f"有 {len(pics)} 张图，缩略图可在记忆页看；这里是存图时看图模型写的描述"
    count, last = conn.execute("SELECT count(*), max(at) FROM hits WHERE memory_id=?", (row["id"],)).fetchone()
    out["recalled"] = {"count": count, "last": last}
    if row["kind"] == "event":
        out["evidence"] = [{"role": e[0], "text": e[1], "at": e[2]} for e in conn.execute(
            "SELECT role, text, at FROM evidence WHERE memory_id=? AND active=1 ORDER BY ts", (row["id"],))]
    return out


def related_of(conn: sqlite3.Connection, memory_id: str) -> list[dict]:
    out = []
    for r in conn.execute(
            "SELECT r.a, r.type, r.note, m.id, m.kind, m.title, m.date, m.status FROM relations r "
            "JOIN memories m ON m.id = CASE WHEN r.a=? THEN r.b ELSE r.a END WHERE r.a=? OR r.b=? "
            "ORDER BY m.date", (memory_id, memory_id, memory_id)):
        item = {"id": f"{r['kind']}:{r['id']}", "title": r["title"], "date": r["date"], "relation": r["type"]}
        if r["type"] not in SYMMETRIC:
            item["direction"] = "这条→那条" if r["a"] == memory_id else "那条→这条"
        if r["note"]:
            item["note"] = r["note"][:120]
        if r["status"] != "active":
            item["status"] = r["status"]
        out.append(item)
    return out


def link(conn: sqlite3.Connection, a: str, b: str, kind: str, note: str, origin: str) -> None:
    if a == b:
        return
    if kind in SYMMETRIC and b < a:
        a, b = b, a
    conn.execute("INSERT OR IGNORE INTO relations VALUES (?,?,?,?,?,?)", (a, b, kind, note[:500], origin, store.now()))


def add_revision(conn: sqlite3.Connection, memory_id: str, reason: str, actor: str) -> None:
    row = conn.execute("SELECT * FROM memories WHERE id=?", (memory_id,)).fetchone()
    fields = {k: (json.loads(row[k]) if k in ("moods", "cues") else row[k]) for k in EDITABLE if k not in ("title", "body")}
    fields["quotes"] = [{"speaker": q[0], "text": q[1]} for q in
                        conn.execute("SELECT speaker, text FROM quotes WHERE memory_id=? ORDER BY ordinal", (memory_id,))]
    pics = images.snapshot(conn, memory_id)
    if pics:
        fields["images"] = pics
    conn.execute("INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?)",
                 (memory_id, row["revision"], row["title"], row["body"], store.dumps(fields), reason, actor, store.now()))


def verify_quote(conn: sqlite3.Connection, speaker: str, said: str, date: str | None) -> int | None:
    """原话库里找这句话（有日期就只找前后 3 天）。找不到不报错，只是不标"已核对"。"""
    pattern = "%" + said.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    where, params = "role=? AND text LIKE ? ESCAPE '\\'", [speaker, pattern]
    center = store.epoch(date + "T12:00:00+08:00") if date else None
    if center is not None:
        where += " AND ts BETWEEN ? AND ?"
        params += [center - 3.5 * 86400, center + 3.5 * 86400]
    row = conn.execute(f"SELECT id FROM raw_messages WHERE {where} ORDER BY ts DESC LIMIT 1", params).fetchone()
    return row[0] if row else None


def set_quotes(conn: sqlite3.Connection, memory_id: str, quotes: list[dict], date: str | None) -> list[dict]:
    conn.execute("DELETE FROM quotes WHERE memory_id=?", (memory_id,))
    out = []
    for i, q in enumerate(quotes):
        raw_id = verify_quote(conn, q["speaker"], q["text"], date)
        conn.execute("INSERT INTO quotes (memory_id, speaker, text, verified_raw_id, ordinal) VALUES (?,?,?,?,?)",
                     (memory_id, q["speaker"], q["text"], raw_id, i))
        out.append({"text": q["text"][:40], "verified": raw_id is not None})
    return out


def reindex(conn: sqlite3.Connection, memory_id: str) -> None:
    row = conn.execute("SELECT title, body, cues, moods, milestone, date, created_at FROM memories WHERE id=?",
                       (memory_id,)).fetchone()
    said = [r[0] for r in conn.execute("SELECT text FROM quotes WHERE memory_id=?", (memory_id,))]
    extra = " ".join(json.loads(row["cues"]) + json.loads(row["moods"]) + [row["milestone"]] + said
                     + images.terms(conn, memory_id))   # 图片描述和备注也能按关键词搜到
    day = row["date"] or row["created_at"][:10]
    if re.match(r"^\d{4}-\d{2}-\d{2}", day):           # 日期记号（d20261104 m202611 y2026），按日子主动搜能对上
        extra += f" d{day[:4]}{day[5:7]}{day[8:10]} m{day[:4]}{day[5:7]} y{day[:4]}"
    conn.execute("DELETE FROM memory_terms WHERE memory_id=?", (memory_id,))
    conn.execute("INSERT INTO memory_terms VALUES (?,?,?,?)",
                 (memory_id, fts_text(row["title"]), fts_text(row["body"]), fts_text(extra)))


def insert_scene(conn: sqlite3.Connection, memory_id: str, *, title: str, body: str, date: str | None,
                 moods: list[str], cues: list[str], milestone: str, importance: int | None,
                 source_event_id: str | None, origin: str, actor: str, extra: dict) -> None:
    now = store.now()
    conn.execute(
        "INSERT INTO memories (id, kind, status, title, body, date, moods, cues, milestone, importance, "
        "source_event_id, revision, origin, extra, created_at, updated_at) "
        "VALUES (?, 'scene', 'active', ?,?,?,?,?,?,?,?,1,?,?,?,?)",
        (memory_id, title, body, date or "", store.dumps(moods), store.dumps(cues), milestone, importance,
         source_event_id, origin, store.dumps(extra), now, now))
    add_revision(conn, memory_id, "新建", actor)


def update(conn: sqlite3.Connection, memory_id: str, changes: dict, *, reason: str, actor: str,
           force: bool = False) -> None:
    """改字段、revision+1、留一版修订；正文或 cues 变了就排队重算向量。force：只改了原话/关联也留一版。"""
    if not changes and not force:
        return
    if set(changes) - set(EDITABLE):
        raise ValueError("不能改的字段")
    sets = "".join(f"{k}=?, " for k in changes)
    values = [store.dumps(v) if k in ("moods", "cues") else v for k, v in changes.items()]
    conn.execute(f"UPDATE memories SET {sets}revision=revision+1, updated_at=? WHERE id=?",
                 (*values, store.now(), memory_id))
    add_revision(conn, memory_id, reason, actor)
    reindex(conn, memory_id)
    if {"body", "cues"} & changes.keys():
        vectors.queue(conn, memory_id)


def record_hits(conn: sqlite3.Connection, ids: list[str], kind: str, session: str = "") -> None:
    now = store.now()
    conn.executemany("INSERT INTO hits (memory_id, kind, session, at) VALUES (?,?,?,?)",
                     [(i, kind, session, now) for i in ids])
