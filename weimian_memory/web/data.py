"""记忆页要读的：记忆列表/搜索、一条的全文、修改历史、顶部的数字。只读，不记"被想起"。"""
from __future__ import annotations

import base64
import difflib
import json

from .. import memories, store
from ..fields import BadRequest
from .render import STATUS, preview

DAY = "COALESCE(NULLIF(m.date,''), substr(m.created_at,1,10))"
STATUSES = {"active": ("active",), "outdated": ("outdated",), "archived": ("archived",),
            "all": ("active", "outdated", "archived", "superseded")}
UNUSED = "m.kind='scene' AND m.status='active' AND NOT EXISTS (SELECT 1 FROM hits h WHERE h.memory_id=m.id)"
PAGE = 20


class NotFound(LookupError):
    """→ 404"""


def find(conn, key: str):
    try:
        return memories.resolve(conn, key)
    except BadRequest:
        raise NotFound(f"没有这条记忆：{str(key)[:60]}") from None


def table_exists(conn, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def encode(*values) -> str:
    return base64.urlsafe_b64encode(json.dumps(values, ensure_ascii=False).encode()).decode()


def decode(cursor: str, n: int) -> list:
    try:
        values = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
    except Exception:
        values = None
    if not isinstance(values, list) or len(values) != n:
        raise BadRequest("cursor 不对，用上一页给的 next_cursor")
    return values


def marks(values) -> str:
    return ",".join("?" * len(values))


def hit_stats(conn, ids) -> dict[str, tuple[int, str | None]]:
    ids = list(ids)
    if not ids:
        return {}
    return {r[0]: (r[1], r[2]) for r in conn.execute(
        f"SELECT memory_id, count(*), max(at) FROM hits WHERE memory_id IN ({marks(ids)}) GROUP BY memory_id", ids)}


def card(row, hits=None, scenes=None, n: int = 90) -> dict:
    count, last = (hits or {}).get(row["id"], (0, None))
    out = {"id": row["id"], "ref": memories.ref(row), "kind": row["kind"], "status": row["status"],
           "title": row["title"], "date": row["date"] or row["created_at"][:10], "dated": bool(row["date"]),
           "moods": json.loads(row["moods"]), "milestone": row["milestone"], "pinned": bool(row["pinned"]),
           "preview": preview(row["body"], n), "recalled": {"count": count, "last": last},
           "favorite": bool(row["favorite"]), "quiet": bool(row["quiet"]), "doubt": row["doubt"]}
    return out


def cards(conn, rows, n: int = 90) -> list[dict]:
    ids = [r["id"] for r in rows]
    hits = hit_stats(conn, ids)
    return [card(r, hits, None, n) for r in rows]


def like(word: str) -> str:
    return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def list_memories(path, *, q: str = "", kind: str = "", status: str = "active", mood: str = "",
                  cursor: str | None = None, limit: int = PAGE, fav: bool = False) -> dict:
    """按记忆日期从新到旧。q 按字面找（标题、正文、想起它的说法、情绪、里程碑、原话、ID），几个词用空格分开要都有。
    11-22 去掉事件层：只列 Scene（kind 参数照收不用）；旧 Event 行留档不显示。"""
    statuses = STATUSES.get(status or "active")
    if statuses is None:
        raise BadRequest("status 只能是 active / outdated / archived / all")
    where, params = [f"m.kind='scene'", f"m.status IN ({marks(statuses)})"], list(statuses)   # 11-22 起只列 Scene
    if fav:
        where.append("m.favorite=1")
    if mood:
        where.append("EXISTS (SELECT 1 FROM json_each(m.moods) WHERE value=?)")
        params.append(mood)
    e = " ESCAPE '\\'"
    for word in (q or "").split()[:6]:
        where.append(f"(m.title LIKE ?{e} OR m.body LIKE ?{e} OR m.cues LIKE ?{e} OR m.moods LIKE ?{e} OR "
                     f"m.milestone LIKE ?{e} OR m.id=? OR EXISTS (SELECT 1 FROM quotes q WHERE q.memory_id=m.id "
                     f"AND q.text LIKE ?{e}))")
        params += [like(word)] * 5 + [word.split(":", 1)[-1], like(word)]
    with store.reading(path) as conn:
        total = conn.execute(f"SELECT count(*) FROM memories m WHERE {' AND '.join(where)}", params).fetchone()[0]
        if cursor:
            where.append(f"({DAY}, m.id) < (?, ?)")
            params += decode(cursor, 2)
        rows = conn.execute(f"SELECT m.*, {DAY} AS d FROM memories m WHERE {' AND '.join(where)} "
                            f"ORDER BY d DESC, m.id DESC LIMIT ?", (*params, limit + 1)).fetchall()
        items = cards(conn, rows[:limit])
    out = {"items": items, "total": total, "next_cursor": None}
    if len(rows) > limit:
        out["next_cursor"] = encode(rows[limit - 1]["d"], rows[limit - 1]["id"])
    return out


RELATION = {"related": "有关", "echoes": "彼此回响", "contrasts_with": "形成对照", "conflicts": "说法有出入",
            "continues": ("接着它发生", "它接着这条发生"), "resolves": ("后来落地了它", "让这条落地"),
            "evidenced_by": ("由它印证", "印证了它"), "updates": ("这条是新版，替代了它", "它是新版，替代了这条")}
ORIGIN = {"legacy-import": "从旧系统搬来", "write": "{ai}自己写的", "promote": "沉淀写成", "organize": "自动整理"}


def relation_label(kind: str, direction: str | None) -> str:
    label = RELATION.get(kind, kind)
    if isinstance(label, tuple):
        return label[0] if direction != "那条→这条" else label[1]
    return label


def title_of(conn, memory_id: str | None) -> str:
    if not memory_id:
        return ""
    row = conn.execute("SELECT title FROM memories WHERE id=?", (memory_id,)).fetchone()
    return row[0] if row else ""


def detail(path, key: str) -> dict:
    """一条的全部：正文、情绪、原话、关联、被想起、来源（Event 还有原话证据、沉淀状态、写成的 Scene）。"""
    with store.reading(path) as conn:
        row = find(conn, key)
        out = memories.full(conn, row)
        if row["kind"] == "scene":
            out.pop("quotes", None)
            # 11-22 起原话证据都挂在 Scene 自己身上：给绑的原话和它们首尾之间的完整聊天
            out["evidence"] = [dict(item) for item in conn.execute(
                "WITH anchors AS (SELECT e.*, r.ts AS raw_ts, r.session AS raw_session FROM evidence e "
                "LEFT JOIN raw_messages r ON r.id=e.raw_id WHERE e.active=1 AND e.memory_id=?), "
                "spans AS (SELECT raw_session, min(raw_ts) AS first, max(raw_ts) AS last FROM anchors "
                "WHERE raw_ts IS NOT NULL AND raw_session<>'' GROUP BY raw_session), "
                "lines AS (SELECT role,text,at,ts,raw_id,CASE WHEN raw_id IS NULL THEN id END AS fallback FROM anchors "
                "UNION SELECT r.role,r.text,r.at,r.ts,r.id,NULL FROM spans s "
                "JOIN raw_messages r ON r.session=s.raw_session AND r.ts BETWEEN s.first AND s.last "
                "WHERE coalesce(json_extract(r.extra,'$.superseded'),0)!=1) "
                "SELECT role,text,at FROM lines WHERE role IN ('user','assistant') ORDER BY ts,raw_id,fallback",
                (row["id"],))]
            from .. import drafts
            got = drafts.by_scene(conn, row["id"])
            if got:
                out["draft"] = {"id": got["id"], "status": got["status"],
                                "feeling": json.loads(row["extra"] or "{}").get("feeling", "")}
        out.update(id=row["id"], ref=memories.ref(row), kind=row["kind"], status=row["status"],
                   status_label=STATUS[row["status"]], pinned=bool(row["pinned"]), origin=row["origin"],
                   importance=row["importance"], moods=json.loads(row["moods"]), milestone=row["milestone"],
                   favorite=bool(row["favorite"]), quiet=bool(row["quiet"]), doubt=row["doubt"],
                   date=row["date"], shown_date=row["date"] or row["created_at"][:10])
        out["hits"] = {k: n for k, n in conn.execute(
            "SELECT kind, count(*) FROM hits WHERE memory_id=? GROUP BY kind", (row["id"],))}
        out["revisions"] = conn.execute("SELECT count(*) FROM revisions WHERE memory_id=?", (row["id"],)).fetchone()[0]
        for item in out.get("related", []):
            item["bare"] = item["id"].split(":", 1)[1]
            item["label"] = relation_label(item["relation"], item.get("direction"))
        if row["replaced_by"]:
            out["replaced_by"] = {"id": row["replaced_by"], "title": title_of(conn, row["replaced_by"])}
        out["replaces"] = [{"id": r[0], "title": r[1]} for r in conn.execute(
            "SELECT id, title FROM memories WHERE replaced_by=? ORDER BY date", (row["id"],))]
        extra = json.loads(row["extra"])
        out["span"] = [extra.get("source_started_at") or "", extra.get("source_ended_at") or ""]
    return out


FIELD_NAMES = {"title": "标题", "body": "正文", "date": "日期", "moods": "情绪", "cues": "想起它的说法",
               "milestone": "里程碑", "status": "状态", "replaced_by": "指向新版", "quotes": "原话", "images": "图片"}


def _fields(rev) -> dict:
    try:
        value = json.loads(rev["fields"] or "{}")
    except ValueError:
        value = {}
    return value if isinstance(value, dict) else {}


def _show(key: str, value) -> str:
    if key == "status":
        return STATUS.get(value or "active") or "有效"
    if key == "quotes":
        return "；".join(f"{q.get('speaker')}: {q.get('text')}" for q in value or []) or "（无）"
    if key == "images":
        return f"{len(value or [])} 张"
    if isinstance(value, list):
        return "、".join(map(str, value)) or "（无）"
    return str(value) if value not in (None, "") else "（无）"


def history(path, key: str) -> dict:
    """修改历史：每一版是改完以后的样子；和上一版比改了哪些字段，标题/正文按字比出增删。"""
    with store.reading(path) as conn:
        row = find(conn, key)
        revs = conn.execute("SELECT * FROM revisions WHERE memory_id=? ORDER BY number", (row["id"],)).fetchall()
    items, before = [], None
    for rev in revs:
        fields = _fields(rev)
        item = {"number": rev["number"], "at": rev["at"], "actor": rev["actor"], "reason": rev["reason"],
                "title": rev["title"], "body": rev["body"], "changes": [], "first": before is None}
        if before is not None:
            old_fields = _fields(before)
            for k, label in (("title", "标题"), ("body", "正文")):
                if rev[k] != before[k]:
                    item["changes"].append({"field": k, "label": label, "diff": diff(before[k], rev[k])})
            for k in ("date", "moods", "cues", "milestone", "status", "replaced_by", "quotes", "images"):
                old = old_fields.get(k)
                if k == "quotes" and "quotes_before" in fields:        # 记忆页改原话时记下的改之前的样子
                    old, old_fields = fields["quotes_before"], {**old_fields, "quotes": fields["quotes_before"]}
                elif k == "quotes" and len(items) == 1:
                    # 新建时第一版先存、原话后写（writes.save），第一版快照里的原话总是空的，拿它比会误报"加了原话"
                    continue
                if k in fields and k in old_fields and fields[k] != old:
                    item["changes"].append({"field": k, "label": FIELD_NAMES[k], "old": _show(k, old),
                                            "new": _show(k, fields[k])})
        items.append(item)
        before = rev
    return {"id": row["id"], "ref": memories.ref(row), "title": row["title"], "kind": row["kind"],
            "revision": row["revision"], "items": items[::-1]}


def diff(old: str, new: str, context: int = 24) -> list[list[str]]:
    """按字比：[["same"|"del"|"add", 文字], …]；没改的长段只留前后几个字。改得面目全非就整段旧的/新的。"""
    old, new = old or "", new or ""
    if len(old) + len(new) > 30000:
        return [["del", old], ["add", new]]
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    if matcher.ratio() < 0.3:
        return [["del", old], ["add", new]]
    out = []
    ops = matcher.get_opcodes()
    for i, (tag, a1, a2, b1, b2) in enumerate(ops):
        if tag == "equal":
            text = old[a1:a2]
            if len(text) > context * 2 + 1:
                head = text[:context] if i > 0 else ""
                tail = text[-context:] if i < len(ops) - 1 else ""
                text = head + "…" + tail
            out.append(["same", text])
            continue
        if a2 > a1:
            out.append(["del", old[a1:a2]])
        if b2 > b1:
            out.append(["add", new[b1:b2]])
    return out


def badges(path) -> dict:
    """顶部标签上的数字：待处理的记忆稿、整理失败的段。"""
    with store.reading(path) as conn:
        pending = conn.execute("SELECT count(*) FROM drafts WHERE status='pending'").fetchone()[0]
        failed = conn.execute("SELECT count(*) FROM organize_segments WHERE status='failed'").fetchone()[0]
    return {"drafts": pending, "organize": failed}


def overview(path) -> dict:
    with store.reading(path) as conn:
        one = lambda sql, *p: conn.execute(sql, p).fetchone()[0]  # noqa: E731
        counts = {f"{k}_{s}": n for k, s, n in conn.execute("SELECT kind, status, count(*) FROM memories WHERE kind='scene' GROUP BY 1, 2")}
        moods = [{"mood": r[0], "count": r[1]} for r in conn.execute(
            "SELECT j.value, count(*) FROM memories m, json_each(m.moods) j WHERE m.kind='scene' AND m.status IN ('active','outdated') "
            "GROUP BY j.value ORDER BY count(*) DESC, j.value LIMIT 16")]
        out = {"counts": counts, "never_used": one(f"SELECT count(*) FROM memories m WHERE {UNUSED}"),
               "duplicate_pairs_open": one("SELECT count(*) FROM duplicate_pairs p JOIN memories x ON x.id=p.a "
                                           "JOIN memories y ON y.id=p.b WHERE p.status='open' AND x.status='active' "
                                           "AND y.status='active'"),
               "vectors_pending": one("SELECT count(*) FROM vector_pending"), "moods": moods}
    out.update(badges(path))
    return out
