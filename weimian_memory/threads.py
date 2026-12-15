"""线索：把同一件持续的事（比如「树洞号小红书」「小金库」「六级备考」）的记忆按日期串成一条线。

每条线 = 名字 + 一串条目（日期、哪条记忆、一句话"这次发生了什么"，有数字就写数字）。这样一个月前发了 5 篇、
这个月 9 篇这种变化能直接看出来，而不是散在几十条记忆里互相打架。

- 线索只由 AI（工具 memory_threads attach）或她（记忆页）建。11-11 试过让模型自己给全部旧记忆归线，起了「关系确认与重要时刻」
  这种大筐、把不相干的挂一起，用户说乱，删了；backfill 留着但默认不开（WEIMIAN_MODEL_THREADS 不设）。
- 新整理的 Event：只往已有的线上挂新进展（organize.py），不新建。
- 用：自动召回的卡片下面带这条线最近几步（recall.py）；工具 memory_threads 列出/读一条线/改名合并；记忆页「线索」。
- 条目里的数字是当时聊天里说的，不是实时数据；钱以小金库账本为准（treasury_status）。
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import uuid
from pathlib import Path

from . import store
from .fields import BadRequest

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS threads (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  note TEXT NOT NULL DEFAULT '',            -- 这条线是什么（一句话，可空）
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS thread_entries (
  thread_id TEXT NOT NULL,
  memory_id TEXT NOT NULL,
  date TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',            -- 这条记忆在这条线上：发生了什么、数字
  origin TEXT NOT NULL DEFAULT '',          -- organize / backfill / assistant / page
  created_at TEXT NOT NULL,
  PRIMARY KEY (thread_id, memory_id)
);
CREATE INDEX IF NOT EXISTS thread_entries_memory ON thread_entries(memory_id);
"""
NAME_MAX = 20
NOTE_MAX = 80
PER_MEMORY = 3
SPACES = re.compile(r"\s+")
_ready: set[str] = set()


def init(path) -> None:
    store.init(Path(path))          # store.init 里会建线索表
    _ready.add(str(path))


def ensure(path) -> None:
    if str(path) not in _ready:
        init(path)


def clean_name(value) -> str:
    name = SPACES.sub("", str(value or "")).strip("「」\"'《》[]【】")
    return name[:NAME_MAX]


def parse_items(value, *, required: bool = False) -> list[dict]:
    """[{"name": "...", "note": "..."}] 或 ["名字"]；名字 2~20 字，一句话最多 80 字，每条记忆最多 3 条线。"""
    if value in (None, "", []):
        if required:
            raise BadRequest("threads 至少一条")
        return []
    if not isinstance(value, list):
        raise BadRequest('threads 要是数组：[{"name": "线索名", "note": "这次发生了什么"}]')
    out, seen = [], set()
    for item in value:
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict):
            raise BadRequest("threads 里每一项要是 {name, note}")
        name = clean_name(item.get("name"))
        if len(name) < 2:
            raise BadRequest("线索名至少 2 个字")
        if name in seen:
            continue
        seen.add(name)
        out.append({"name": name, "note": SPACES.sub(" ", str(item.get("note") or "")).strip()[:NOTE_MAX]})
    if len(out) > PER_MEMORY:
        raise BadRequest(f"一条记忆最多挂 {PER_MEMORY} 条线索")
    return out


def thread_id(conn: sqlite3.Connection, name: str) -> str:
    row = conn.execute("SELECT id FROM threads WHERE name=?", (name,)).fetchone()
    if row:
        return row[0]
    tid = "thread_" + uuid.uuid4().hex[:16]
    now = store.now()
    conn.execute("INSERT INTO threads (id, name, created_at, updated_at) VALUES (?,?,?,?)", (tid, name, now, now))
    return tid


def attach(conn: sqlite3.Connection, memory_id: str, items: list[dict], *, origin: str) -> list[str]:
    """把一条记忆挂到几条线上（同一条线再挂一次就更新那句话）。返回线索名。"""
    row = conn.execute("SELECT date, created_at FROM memories WHERE id=?", (memory_id,)).fetchone()
    if row is None:
        return []
    day = row["date"] or row["created_at"][:10]
    now, names = store.now(), []
    for item in items:
        tid = thread_id(conn, item["name"])
        conn.execute("INSERT INTO thread_entries VALUES (?,?,?,?,?,?) ON CONFLICT(thread_id, memory_id) DO UPDATE "
                     "SET note=CASE WHEN excluded.note!='' THEN excluded.note ELSE thread_entries.note END, date=excluded.date",
                     (tid, memory_id, day, item["note"], origin, now))
        conn.execute("UPDATE threads SET updated_at=? WHERE id=?", (now, tid))
        names.append(item["name"])
    return names


def detach(conn: sqlite3.Connection, memory_id: str, names: list[str]) -> None:
    for name in names:
        conn.execute("DELETE FROM thread_entries WHERE memory_id=? AND thread_id=(SELECT id FROM threads WHERE name=?)",
                     (memory_id, name))


LIVE = "m.kind='scene' AND m.status IN ('active','outdated')"   # 11-22 起旧 Event 留档不显示


def of_memories(conn: sqlite3.Connection, ids: list[str]) -> dict[str, list[str]]:
    if not ids:
        return {}
    out: dict[str, list[str]] = {}
    for mid, name in conn.execute(
            f"SELECT e.memory_id, t.name FROM thread_entries e JOIN threads t ON t.id=e.thread_id "
            f"WHERE e.memory_id IN ({','.join('?' * len(ids))}) ORDER BY t.name", ids):
        out.setdefault(mid, []).append(name)
    return out


def entries(conn: sqlite3.Connection, name: str, *, limit: int | None = None, newest: bool = False) -> list[dict]:
    """一条线上的条目，按日期排（同一天按写入先后）。只算有效/已过时的记忆；过时的标出来。"""
    order = "DESC" if newest else "ASC"
    sql = (f"SELECT e.date, e.note, m.id, m.kind, m.title, m.status FROM thread_entries e "
           f"JOIN threads t ON t.id=e.thread_id JOIN memories m ON m.id=e.memory_id "
           f"WHERE t.name=? AND {LIVE} ORDER BY e.date {order}, m.created_at {order}")
    rows = conn.execute(sql + (" LIMIT ?" if limit else ""), (name, limit) if limit else (name,)).fetchall()
    out = []
    for r in rows:
        item = {"date": r["date"], "note": r["note"] or r["title"], "id": f"{r['kind']}:{r['id']}", "title": r["title"]}
        if r["status"] == "outdated":
            item["status"] = "已过时"
        out.append(item)
    return out


def listing(conn: sqlite3.Connection, *, min_entries: int = 1, limit: int = 100) -> list[dict]:
    rows = conn.execute(
        f"SELECT t.name, t.note, count(*) AS n, min(e.date) AS first, max(e.date) AS last FROM threads t "
        f"JOIN thread_entries e ON e.thread_id=t.id JOIN memories m ON m.id=e.memory_id WHERE {LIVE} "
        f"GROUP BY t.id HAVING n >= ? ORDER BY last DESC, n DESC LIMIT ?", (min_entries, limit)).fetchall()
    return [{"name": r["name"], "count": r["n"], "first": r["first"], "last": r["last"],
             **({"note": r["note"]} if r["note"] else {})} for r in rows]


def names_for_prompt(conn: sqlite3.Connection, limit: int = 80) -> list[str]:
    """给模型看的现有线索名（最近活跃的在前），让它尽量沿用，不要另起一个近义的。"""
    return [r["name"] for r in listing(conn, limit=limit)]


def trail(conn: sqlite3.Connection, memory_id: str, *, steps: int = 4) -> list[dict]:
    """召回卡片用：这条记忆所在的每条线，最近几步（含这一条在第几步）。"""
    out = []
    for name in of_memories(conn, [memory_id]).get(memory_id, []):
        items = entries(conn, name)
        if len(items) < 2:
            continue
        at = next((i for i, e in enumerate(items) if e["id"].endswith(":" + memory_id)), None)
        out.append({"name": name, "count": len(items), "position": None if at is None else at + 1,
                    "recent": items[-steps:]})
    return out


def trail_lines(trails: list[dict]) -> list[str]:
    lines = []
    for t in trails:
        where = f"这条是第 {t['position']} 步，" if t["position"] else ""
        lines.append(f"thread: {t['name']}（{where}共 {t['count']} 步，最近："
                     + "；".join(f"{e['date'][5:] or '?'} {e['note']}" for e in t["recent"]) + "）")
    if lines:
        lines.append("  整条线用 memory_threads(action=read, name=…) 看；数字是当时聊天里说的，钱以小金库账本为准")
    return lines


def rename(conn: sqlite3.Connection, old: str, new: str) -> dict:
    """改名；新名字已经有了就合并过去（同一条记忆两边都有时留新那边的一句话）。"""
    old, new = clean_name(old), clean_name(new)
    if len(new) < 2:
        raise BadRequest("新名字至少 2 个字")
    src = conn.execute("SELECT id FROM threads WHERE name=?", (old,)).fetchone()
    if src is None:
        raise BadRequest(f"没有叫「{old}」的线索（先 action=list 看名字）")
    dst = conn.execute("SELECT id FROM threads WHERE name=?", (new,)).fetchone()
    if dst is None:
        conn.execute("UPDATE threads SET name=?, updated_at=? WHERE id=?", (new, store.now(), src[0]))
        return {"renamed": old, "to": new}
    if dst[0] == src[0]:
        return {"renamed": old, "to": new}
    conn.execute("INSERT OR IGNORE INTO thread_entries SELECT ?, memory_id, date, note, origin, created_at "
                 "FROM thread_entries WHERE thread_id=?", (dst[0], src[0]))
    conn.execute("DELETE FROM thread_entries WHERE thread_id=?", (src[0],))
    conn.execute("DELETE FROM threads WHERE id=?", (src[0],))
    conn.execute("UPDATE threads SET updated_at=? WHERE id=?", (store.now(), dst[0]))
    return {"merged": old, "into": new}


# ---------- 工具 memory_threads ----------

TOOL_DESCRIPTION = (
    "「线索」：一件会持续变化、值得前后对照的具体的事（某个账号发了几篇/多少赞、小金库余额、某场考试的复习进度、一个存钱目标），"
    "按日期串成时间线，每一步一句话、有数字写数字。什么时候建：她问到「之前怎样、现在怎样、变了多少」，或者同一件具体的事你已经搜到三四条以上散着的记忆时——"
    "先 search_memory_direct 找全，再逐条 action=attach（id + name + note）。名字要具体（「树洞号小红书」，不要「重要时刻」「日常」这种大筐）。"
    "只挂主要在讲这件事的记忆；一条记忆里混着好几件事、这件事只是其中一段，就不挂（宁可少挂）。"
    "action=list 看有哪些；action=read 给 name 读整条线（newest=true 从新到旧）——想知道变了多少先读它，别凭印象估；"
    "action=detach 取下挂错的；action=rename 改名或合并（name 旧名，to 新名）。"
    "线上的数字是当时聊天里说的；小金库的钱以 treasury_status 为准。")
TOOL_PARAMETERS = {"type": "object", "properties": {
    "action": {"type": "string", "enum": ["list", "read", "attach", "detach", "rename"]},
    "name": {"type": "string", "description": "线索名"},
    "to": {"type": "string", "description": "rename 时的新名字"},
    "id": {"type": "string", "description": "attach/detach：记忆 ID（scene:…）"},
    "note": {"type": "string", "description": "attach：这条记忆在这条线上发生了什么，有数字写数字，80 字内"},
    "newest": {"type": "boolean"},
    "limit": {"type": "integer", "minimum": 1, "maximum": 200}},
    "required": ["action"]}


def tool(path, args: dict, *, actor: str = "assistant") -> dict:
    from . import memories
    from .fields import choice, limit, text
    ensure(path)
    action = choice(args.get("action"), {"list", "read", "attach", "detach", "rename"}, "action") or "list"
    if action == "list":
        with store.reading(path) as conn:
            items = listing(conn, limit=limit(args.get("limit"), 100, 200))
        return {"threads": items, "note": "用 action=read 和 name 看整条线" if items else "还没有线索"}
    name = clean_name(text(args, "name", required=True, limit=40))
    if action == "read":
        k = limit(args.get("limit"), 60, 200)
        with store.reading(path) as conn:
            if conn.execute("SELECT 1 FROM threads WHERE name=?", (name,)).fetchone() is None:
                close = [r["name"] for r in listing(conn) if name[:2] in r["name"] or r["name"][:2] in name][:8]
                raise BadRequest(f"没有叫「{name}」的线索" + (f"，像的有：{'、'.join(close)}" if close else "（先 action=list）"))
            all_items = entries(conn, name)
        newest = bool(args.get("newest"))
        shown = (all_items[::-1] if newest else all_items)[:k]
        out = {"name": name, "count": len(all_items), "order": "从新到旧" if newest else "从早到晚", "steps": shown,
               "note": "数字是当时聊天里说的；看全文用 read_memory_bucket(bucket_id=id)"}
        if all_items:
            out["span"] = f"{all_items[0]['date']} 到 {all_items[-1]['date']}"
        if len(all_items) > k:
            out["more"] = f"还有 {len(all_items) - k} 步没列出，加大 limit 或换 newest"
        return out
    with store.transaction(path) as conn:
        if action == "rename":
            return rename(conn, name, text(args, "to", required=True, limit=40))
        row = memories.resolve(conn, text(args, "id", required=True, limit=200))
        if action == "detach":
            detach(conn, row["id"], [name])
            return {"detached": name, "id": memories.ref(row)}
        items = parse_items([{"name": name, "note": args.get("note") or ""}], required=True)
        have = of_memories(conn, [row["id"]]).get(row["id"], [])
        if name not in have and len(have) >= PER_MEMORY:
            raise BadRequest(f"这条记忆已经挂了 {PER_MEMORY} 条线索：{'、'.join(have)}，先 detach 一条")
        attach(conn, row["id"], items, origin=actor)
        return {"attached": name, "id": memories.ref(row), "steps": len(entries(conn, name))}


# ---------- 旧记忆补归线 ----------

BACKFILL_SYSTEM = """你在帮{ai_name}整理和{user_name}的记忆，把它们按「线索」串起来。线索 = 一件持续了一段时间、以后还会接着发生的事，
不限种类，比如：一个账号或创作（小红书、写文）、钱（小金库、生活费、某个存钱目标、欠账）、考试和学习计划、一个长期在做的项目或功能、身体和作息（经期、失眠、某个病）、一个反复聊的人（室友、家人、朋友）、两个人之间的约定、习惯、玩笑梗、关系里一步步的变化、一个兴趣或一部追着看的剧、一件在等的事（快递、比赛、结果）。

给你一批记忆（日期、标题、开头一段）。对每一条：属于哪条线索就写上，不属于任何持续的事（一次性的玩笑、随口的闲聊）就不写。
- 优先沿用「已有线索」里的名字，同一件事不要另起一个近义的新名字；确实是新的持续的事才起新名，2~12 字，说清是哪件事。
- 一条记忆最多 3 条线索，通常 0~1 条。别为了串而串：只有以后回看"这件事是怎么变过来的"有用才挂。
- note 一句话写这条记忆在这条线上发生了什么，有数字一定写数字（第几篇、多少赞、多少钱、多少分、第几天），不超过 40 字。

只返回 JSON：{{"items": [{{"n": 编号, "threads": [{{"name": "线索名", "note": "这次发生了什么"}}]}}]}}
没有线索的条目可以不列。直接输出 JSON，不要分析。"""
BATCH = 40
PREVIEW = 260


def _pending(conn: sqlite3.Connection, k: int) -> list[sqlite3.Row]:
    from .search import Filters
    where, params = Filters(statuses=("active",)).where()
    return conn.execute(
        f"SELECT m.id, m.kind, m.title, m.body, COALESCE(NULLIF(m.date,''), substr(m.created_at,1,10)) AS d "
        f"FROM memories m WHERE {where} AND NOT EXISTS (SELECT 1 FROM meta WHERE key='thread_scanned:'||m.id) "
        f"ORDER BY d, m.created_at LIMIT ?", (*params, k)).fetchall()


def backfill_left(path) -> int:
    ensure(path)
    with store.reading(path) as conn:
        return len(_pending(conn, 100000))


async def backfill(path, llm, *, names: dict | None = None, batches: int = 50) -> dict:
    """旧记忆按日期从早到晚一批批归线。某一批模型出错就停（下次接着来），返回做了几批、挂了几条。"""
    from .text import evidence_text
    ensure(path)
    names = names or {}
    system = BACKFILL_SYSTEM.format(ai_name=names.get("ai_name") or "AI", user_name=names.get("user_name") or "用户")
    done = linked = 0
    for _ in range(batches):
        with store.reading(path) as conn:
            rows = _pending(conn, BATCH)
            known = names_for_prompt(conn)
        if not rows:
            break
        lines = ["已有线索：" + ("、".join(known) if known else "（还没有）"), "", "这批记忆："]
        for i, r in enumerate(rows, 1):
            body = SPACES.sub(" ", evidence_text(r["body"]) if r["kind"] == "scene" else r["body"])[:PREVIEW]
            lines.append(f"[{i}] {r['d']}｜{r['title']}｜{body}")
        lines += ["", '直接输出 JSON（以 {"items" 开头）。']
        try:
            reply = await llm.complete("memory_threads", system, "\n".join(lines), max_tokens=4096, temperature=0.2)
            plan = _parse_backfill(reply.text, len(rows))
        except Exception as exc:
            log.warning("线索补归线这一批失败，下次接着：%s", str(exc)[:200])
            return {"batches": done, "linked": linked, "error": str(exc)[:200], "left": backfill_left(path)}
        with store.transaction(path) as conn:
            for i, r in enumerate(rows, 1):
                if plan.get(i):
                    linked += len(attach(conn, r["id"], plan[i], origin="backfill"))
                conn.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", ("thread_scanned:" + r["id"], store.now()))
        done += 1
    return {"batches": done, "linked": linked, "left": backfill_left(path)}


def _parse_backfill(text: str, n: int) -> dict[int, list[dict]]:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("没有 JSON")
    data = json.loads(text[start:end + 1])
    out: dict[int, list[dict]] = {}
    for item in data.get("items") or []:
        if not isinstance(item, dict) or type(item.get("n")) is not int or not 1 <= item["n"] <= n:
            continue
        try:
            got = parse_items(item.get("threads"))
        except BadRequest:
            continue
        if got:
            out[item["n"]] = got
    return out


def mark_scanned(conn: sqlite3.Connection, memory_id: str) -> None:
    """新写的记忆：整理时已经归过线（或者模型判断不属于任何线），补归线不再看它。"""
    conn.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", ("thread_scanned:" + memory_id, store.now()))
