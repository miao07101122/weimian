"""Idempotent raw-message ingestion from committed Home rows."""
from datetime import datetime, timezone
import json

from . import archive, drafts, rawindex, store


def record(path, session, messages):
    added = []
    with store.transaction(path) as conn:
        for item in messages:
            key = "home:" + item["id"]
            if conn.execute("SELECT 1 FROM home_raw_tombstones WHERE id=?", (item["id"],)).fetchone():
                continue
            if conn.execute("SELECT 1 FROM raw_messages WHERE source=? AND message_id=? AND message_id LIKE 'home:%'",
                            (archive.SOURCE, key)).fetchone():
                continue
            text = item["content"].strip()
            if not text:
                continue
            at = datetime.fromtimestamp(item["ts"], timezone.utc).isoformat()
            added.append(conn.execute(
                "INSERT INTO raw_messages(session,role,text,at,ts,source,message_id,extra) VALUES (?,?,?,?,?,?,?,?)",
                (session, item["role"], text, at, item["ts"], archive.SOURCE, key,
                 store.dumps({"home_id": item["id"], "timestamp_source": "home"})),
            ).lastrowid)
        rawindex.index_ids(conn, added)
    return len(added)


def forget(path, home_ids):
    with store.transaction(path) as conn:
        conn.executemany("INSERT OR IGNORE INTO home_raw_tombstones(id) VALUES (?)",
                         [(key,) for key in home_ids])
        rows = conn.execute(
            "SELECT id FROM raw_messages WHERE source=? AND message_id LIKE 'home:%' AND message_id IN "
            "(SELECT 'home:' || value FROM json_each(?))",
            (archive.SOURCE, store.dumps(home_ids)),
        )
        return invalidate(conn, [row[0] for row in rows])


def invalidate(conn, ids, *, rewrite=None):
    encoded = store.dumps(ids)
    references = [dict(row) for row in conn.execute(
        "SELECT DISTINCT memory_id, raw_id FROM evidence WHERE active=1 AND raw_id IN "
        "(SELECT value FROM json_each(?))", (encoded,),
    )]
    conn.execute("UPDATE raw_messages SET extra=json_set(extra,'$.superseded',json('true')) "
                 "WHERE id IN (SELECT value FROM json_each(?))", (encoded,))
    affected = []
    rows = conn.execute(
        "SELECT * FROM drafts WHERE status='pending' AND EXISTS "
        "(SELECT 1 FROM json_each(drafts.raw_ids) WHERE value IN (SELECT value FROM json_each(?)))", (encoded,),
    ).fetchall()
    for row in rows:
        kept = list(drafts.said(conn, json.loads(row["raw_ids"])))
        if kept and rewrite and row["id"] in rewrite:
            title, body = rewrite[row["id"]]
            status, reason = "pending", "已按保留的原话重写"
        else:
            title, body = "原话已删除", ""
            status, reason = "rejected", "原话已删除，旧稿不再可用"
        conn.execute(
            "UPDATE drafts SET status=?,title=?,body=?,raw_ids=?,cues='[]',threads='[]',"
            "reason=?,revision=revision+1,updated_at=? WHERE id=?",
            (status, title, body, store.dumps([item["id"] for item in kept]), reason, store.now(), row["id"]),
        )
        affected.append(row["id"])
    return {"raw_ids": ids, "draft_ids": affected, "formal_references": references}
