"""随身的事：他每轮都带在身上的三种短条目。和长期记忆分开存，不参与召回。

- note 便利贴：这几天成立的情况（她这周出差、感冒了、后天考试）。带到 until 那天，过了自动撤；她说没事了就提前摘。
- concern 挂念：他还在意、没了结的事（成绩出来没、那件事后来怎样）。记着问过几次；有下文就了结并写一句后来怎样；
  太久没动静自己淡掉，不会一直挂着。
- promise 说到做到：他答应过、到点要兑现的事（「弄完跟你说」「明天提醒你」）。到点后每轮提醒他，做到了销账；
  过期几天没兑现就收起来，标「没兑现」。

谁来写：他自己用 keep_in_mind 工具写（和计划本一样，后台不替他自动生成），她在记忆页「随身」也能加、能了结。
怎么带：每轮（包括自由活动醒来）在召回卡片后面放一小段，只有他看得到；没有条目就不放。不调模型。
这里的数字（条数上限、默认几天、多久淡掉）是自己定的，线上用着不合适就改下面几个常量。
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone

from . import store
from .fields import BadRequest, Conflict, choice, day, text

SCHEMA = """
CREATE TABLE IF NOT EXISTS carry (
  id TEXT PRIMARY KEY,                       -- 6 位短号，他在工具里用
  kind TEXT NOT NULL CHECK (kind IN ('note','concern','promise')),
  text TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('open','done','dropped')),   -- done 了结/摘掉/兑现；dropped 过期/淡了/没兑现
  until TEXT NOT NULL DEFAULT '',            -- note：带到哪天（北京日期，含当天）
  due_at TEXT NOT NULL DEFAULT '',           -- promise：什么时候该兑现，北京时间 YYYY-MM-DD 或 YYYY-MM-DDTHH:MM
  asked INTEGER NOT NULL DEFAULT 0,          -- concern：问过几次
  asked_at TEXT NOT NULL DEFAULT '',
  touched_at TEXT NOT NULL,                  -- 最近一次有动静（建、改、问、恢复），淡掉按它算
  closed_at TEXT NOT NULL DEFAULT '',
  outcome TEXT NOT NULL DEFAULT '',          -- 了结时一句话：后来怎样 / 为什么收起来
  memory_id TEXT NOT NULL DEFAULT '',        -- 可选：相关的那条记忆
  actor TEXT NOT NULL,                       -- 谁建的：assistant / page
  log TEXT NOT NULL DEFAULT '[]',            -- [{at, actor, what}]
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS carry_status ON carry(status, kind);
"""

BEIJING = timezone(timedelta(hours=8), "Asia/Shanghai")
KINDS = {"note": "便利贴", "concern": "挂念", "promise": "说到做到"}
TEXT_MAX = 120                                           # 一条一句话
OPEN_MAX = {"note": 8, "concern": 10, "promise": 10}     # 每种最多同时开着几条（每轮都带，多了就成了负担）
NOTE_DAYS, NOTE_MAX_DAYS = 3, 45                          # 便利贴没写到哪天就带 3 天；最长 45 天（更久的事该写成记忆）
CONCERN_FADE_DAYS = 21                                   # 挂念这么多天没动静就淡掉
PROMISE_GRACE_DAYS = 3                                   # 约定过了这么多天还没兑现就收起来
JUST_ASKED_DAYS = 2                                      # 挂念刚问过的这几天里提醒他先等她说
SAME = 0.6                                               # 和已有的一条字面重合到这个程度就算同一件事，不重复建
CLOSED_KEEP = 60                                         # 页面上收起来的最多列多少条
NOTE = ("随身的事每轮都会带给你，一条一句话。便利贴写这几天成立的情况，挂念写你还想知道下文的事，"
        "说到做到写你答应过、到点要兑现的事。长期成立的事实不放这里，用 write_memory。")


def _now(now: datetime | None = None) -> datetime:
    return (now or datetime.now(BEIJING)).astimezone(BEIJING)


def _stamp(now: datetime) -> str:
    return now.astimezone(timezone.utc).isoformat(timespec="seconds")


def _local(now: datetime) -> str:
    return now.strftime("%Y-%m-%dT%H:%M")


def _pairs(value: str) -> set[str]:
    chars = [ch for ch in value if ch.isalnum()]
    return {a + b for a, b in zip(chars, chars[1:])} or set(chars)


def same_thing(a: str, b: str) -> bool:
    """两句话字面上是不是同一件事（两字一组的重合度，按短的那句算）。不调模型，宁可漏判不可错并。"""
    x, y = _pairs(a), _pairs(b)
    return bool(x and y) and len(x & y) / min(len(x), len(y)) >= SAME


def _log(row, now: datetime, actor: str, what: str) -> str:
    items = json.loads(row["log"] if row is not None else "[]")
    items.append({"at": _stamp(now), "actor": actor, "what": what})
    return store.dumps(items[-30:])


def parse_due(value) -> str:
    """约定的时间：YYYY-MM-DD（那一天）或 YYYY-MM-DD HH:MM（北京时间）。"""
    if not isinstance(value, str) or not value.strip():
        raise BadRequest("说到做到要写 due：哪天（YYYY-MM-DD）或几点（YYYY-MM-DD HH:MM，北京时间）")
    value = value.strip().replace("T", " ")
    for pattern, out in (("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M"), ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M"),
                         ("%Y-%m-%d", "%Y-%m-%d")):
        try:
            return datetime.strptime(value, pattern).strftime(out)
        except ValueError:
            continue
    raise BadRequest("due 格式是 YYYY-MM-DD 或 YYYY-MM-DD HH:MM（北京时间）")


def parse_until(value, today: date) -> str:
    until = day(value, "until") or (today + timedelta(days=NOTE_DAYS)).isoformat()
    if until < today.isoformat():
        raise BadRequest("until 已经过了；便利贴写的是从现在起这几天的情况")
    if until > (today + timedelta(days=NOTE_MAX_DAYS)).isoformat():
        raise BadRequest(f"便利贴最长带 {NOTE_MAX_DAYS} 天；更久的事写成长期记忆（write_memory），正文里写上截至日期")
    return until


def sweep(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    """到期的收起来：便利贴过了 until、挂念太久没动静、约定过期几天没兑现。返回收了几条。"""
    now = _now(now)
    today = now.date()
    fade = _stamp(now - timedelta(days=CONCERN_FADE_DAYS))
    late = (today - timedelta(days=PROMISE_GRACE_DAYS)).isoformat()
    done = 0
    for row in conn.execute("SELECT * FROM carry WHERE status='open'").fetchall():
        why = None
        if row["kind"] == "note" and row["until"] < today.isoformat():
            why = "到期自动撤了"
        elif row["kind"] == "concern" and row["touched_at"] < fade:
            why = f"{CONCERN_FADE_DAYS} 天没动静，淡了"
        elif row["kind"] == "promise" and row["due_at"][:10] < late:
            why = f"过了 {PROMISE_GRACE_DAYS} 天没兑现"
        if why:
            conn.execute("UPDATE carry SET status='dropped', closed_at=?, outcome=?, log=? WHERE id=?",
                         (_stamp(now), why, _log(row, now, "system", why), row["id"]))
            done += 1
    return done


def needs_sweep(conn: sqlite3.Connection, now: datetime | None = None) -> bool:
    now = _now(now)
    today = now.date().isoformat()
    return conn.execute(
        "SELECT 1 FROM carry WHERE status='open' AND ((kind='note' AND until < ?) OR (kind='concern' AND touched_at < ?) "
        "OR (kind='promise' AND substr(due_at,1,10) < ?)) LIMIT 1",
        (today, _stamp(now - timedelta(days=CONCERN_FADE_DAYS)),
         (now.date() - timedelta(days=PROMISE_GRACE_DAYS)).isoformat())).fetchone() is not None


def item(row, now: datetime | None = None) -> dict:
    now = _now(now)
    out = {"id": row["id"], "kind": row["kind"], "kind_label": KINDS[row["kind"]], "text": row["text"],
           "status": row["status"], "created_at": row["created_at"], "by": row["actor"]}
    if row["kind"] == "note":
        out["until"] = row["until"]
    elif row["kind"] == "promise":
        out["due"] = row["due_at"].replace("T", " ")
        out["is_due"] = row["status"] == "open" and row["due_at"] <= _local(now)
    else:
        out["asked"] = row["asked"]
        if row["asked_at"]:
            out["asked_at"] = row["asked_at"]
    if row["memory_id"]:
        out["memory_id"] = row["memory_id"]
    if row["status"] != "open":
        out["closed_at"] = row["closed_at"]
        out["outcome"] = row["outcome"]
    return out


def _get(conn: sqlite3.Connection, key) -> sqlite3.Row:
    key = str(key or "").strip().lstrip("#")
    row = conn.execute("SELECT * FROM carry WHERE id=?", (key,)).fetchone() if key else None
    if row is None:
        raise BadRequest("没有这一条（id 用 keep_in_mind action=list 里的短号）")
    return row


def add(conn: sqlite3.Connection, kind: str, said: str, *, until=None, due=None, memory_id: str = "", actor: str,
        now: datetime | None = None) -> dict:
    now = _now(now)
    if kind not in KINDS:
        raise BadRequest("kind 只能是 note（便利贴）/ concern（挂念）/ promise（说到做到）")
    said = " ".join((said or "").split())
    if not said:
        raise BadRequest("text 不能为空")
    if len(said) > TEXT_MAX:
        raise BadRequest(f"一条一句话，最多 {TEXT_MAX} 字；经过和细节写成记忆")
    open_rows = conn.execute("SELECT * FROM carry WHERE status='open' AND kind=?", (kind,)).fetchall()
    for row in open_rows:
        if same_thing(row["text"], said):
            return {"status": "exists", "item": item(row, now),
                    "note": "已经有一条差不多的，没重复建；要改用 action=update"}
    if len(open_rows) >= OPEN_MAX[kind]:
        raise Conflict(f"{KINDS[kind]}已经开着 {len(open_rows)} 条（最多 {OPEN_MAX[kind]}）：先把了结的、不在意了的 close 掉")
    values = {"until": "", "due_at": ""}
    if kind == "note":
        values["until"] = parse_until(until, now.date())
    elif kind == "promise":
        values["due_at"] = parse_due(due)
    if memory_id:
        from . import memories
        memory_id = memories.resolve(conn, memory_id)["id"]
    for _ in range(20):
        key = uuid.uuid4().hex[:6]
        if conn.execute("SELECT 1 FROM carry WHERE id=?", (key,)).fetchone() is None:
            break
    stamp = _stamp(now)
    conn.execute("INSERT INTO carry (id, kind, text, status, until, due_at, touched_at, memory_id, actor, log, created_at) "
                 "VALUES (?,?,?,'open',?,?,?,?,?,?,?)",
                 (key, kind, said, values["until"], values["due_at"], stamp, memory_id or "", actor,
                  _log(None, now, actor, "记下"), stamp))
    return {"status": "saved", "item": item(_get(conn, key), now)}


def update(conn: sqlite3.Connection, key, *, said=None, until=None, due=None, actor: str,
           now: datetime | None = None) -> dict:
    now = _now(now)
    row = _get(conn, key)
    if row["status"] != "open":
        raise Conflict("这条已经收起来了；要接着带先 action=reopen")
    sets, params, what = [], [], []
    if said is not None:
        said = " ".join(str(said).split())
        if not said or len(said) > TEXT_MAX:
            raise BadRequest(f"text 不能为空，最多 {TEXT_MAX} 字")
        if said != row["text"]:
            sets.append("text=?"), params.append(said), what.append("改了内容")
    if until is not None:
        if row["kind"] != "note":
            raise BadRequest("只有便利贴有 until")
        value = parse_until(until, now.date())
        if value != row["until"]:
            sets.append("until=?"), params.append(value), what.append(f"改到 {value}")
    if due is not None:
        if row["kind"] != "promise":
            raise BadRequest("只有说到做到有 due")
        value = parse_due(due)
        if value != row["due_at"]:
            sets.append("due_at=?"), params.append(value), what.append(f"改到 {value.replace('T', ' ')}")
    if not sets:
        raise BadRequest("没有要改的内容")
    conn.execute(f"UPDATE carry SET {', '.join(sets)}, touched_at=?, log=? WHERE id=?",
                 (*params, _stamp(now), _log(row, now, actor, "；".join(what)), row["id"]))
    return {"status": "saved", "item": item(_get(conn, row["id"]), now)}


def asked(conn: sqlite3.Connection, key, *, actor: str, now: datetime | None = None) -> dict:
    now = _now(now)
    row = _get(conn, key)
    if row["kind"] != "concern" or row["status"] != "open":
        raise Conflict("只有还开着的挂念能标「问过了」")
    conn.execute("UPDATE carry SET asked=asked+1, asked_at=?, touched_at=?, log=? WHERE id=?",
                 (_stamp(now), _stamp(now), _log(row, now, actor, "问了一次"), row["id"]))
    return {"status": "saved", "item": item(_get(conn, row["id"]), now)}


def close(conn: sqlite3.Connection, key, *, result: str = "done", outcome: str = "", actor: str,
          now: datetime | None = None) -> dict:
    now = _now(now)
    row = _get(conn, key)
    if row["status"] != "open":
        return {"status": "unchanged", "item": item(row, now)}
    if result not in ("done", "dropped"):
        raise BadRequest("result 只能是 done（了结/摘掉/做到了）或 dropped（不管了/没做到）")
    outcome = " ".join((outcome or "").split())[:200]
    default = {("note", "done"): "摘掉了", ("note", "dropped"): "摘掉了", ("concern", "done"): "了结了",
               ("concern", "dropped"): "不挂着了", ("promise", "done"): "做到了", ("promise", "dropped"): "没做到"}
    conn.execute("UPDATE carry SET status=?, closed_at=?, outcome=?, log=? WHERE id=?",
                 (result, _stamp(now), outcome or default[(row["kind"], result)],
                  _log(row, now, actor, default[(row["kind"], result)] + (f"：{outcome}" if outcome else "")), row["id"]))
    return {"status": "saved", "item": item(_get(conn, row["id"]), now)}


def reopen(conn: sqlite3.Connection, key, *, until=None, due=None, actor: str, now: datetime | None = None) -> dict:
    now = _now(now)
    row = _get(conn, key)
    if row["status"] == "open":
        return {"status": "unchanged", "item": item(row, now)}
    count = conn.execute("SELECT count(*) FROM carry WHERE status='open' AND kind=?", (row["kind"],)).fetchone()[0]
    if count >= OPEN_MAX[row["kind"]]:
        raise Conflict(f"{KINDS[row['kind']]}已经开着 {count} 条（最多 {OPEN_MAX[row['kind']]}）")
    new_until, new_due = row["until"], row["due_at"]
    if row["kind"] == "note":
        new_until = parse_until(until, now.date())            # 过期的便利贴恢复要重新给日子（不给就从今天起默认几天）
    elif row["kind"] == "promise" and (due is not None or row["due_at"][:10] < now.date().isoformat()):
        new_due = parse_due(due if due is not None else now.date().isoformat())
    conn.execute("UPDATE carry SET status='open', closed_at='', outcome='', until=?, due_at=?, touched_at=?, log=? "
                 "WHERE id=?", (new_until, new_due, _stamp(now), _log(row, now, actor, "恢复"), row["id"]))
    return {"status": "saved", "item": item(_get(conn, row["id"]), now)}


def listing(conn: sqlite3.Connection, status: str = "open", now: datetime | None = None) -> dict:
    now = _now(now)
    if status == "open":
        rows = conn.execute("SELECT * FROM carry WHERE status='open' ORDER BY kind, CASE kind WHEN 'promise' THEN due_at "
                            "WHEN 'note' THEN until ELSE created_at END, id").fetchall()
    else:
        rows = conn.execute("SELECT * FROM carry WHERE status!='open' ORDER BY closed_at DESC LIMIT ?",
                            (CLOSED_KEEP,)).fetchall()
    return {"items": [item(r, now) for r in rows]}


# ---------- 工具（keep_in_mind） ----------

def tool(path, args: dict, *, actor: str = "assistant", now: datetime | None = None) -> dict:
    action = choice(args.get("action"), {"list", "add", "update", "asked", "close", "reopen"}, "action") or "list"
    if action == "list":
        status = choice(args.get("status"), {"open", "closed"}, "status") or "open"
        with store.transaction(path) as conn:
            sweep(conn, now)
            out = listing(conn, status, now)
        out["note"] = NOTE
        return out
    with store.transaction(path) as conn:
        sweep(conn, now)
        if action == "add":
            return add(conn, text(args, "kind", required=True, limit=20), text(args, "text", required=True, limit=2000),
                       until=args.get("until"), due=args.get("due"), memory_id=text(args, "memory_id", limit=200) or "",
                       actor=actor, now=now)
        key = text(args, "id", required=True, limit=20)
        if action == "update":
            return update(conn, key, said=args.get("text"), until=args.get("until"), due=args.get("due"),
                          actor=actor, now=now)
        if action == "asked":
            return asked(conn, key, actor=actor, now=now)
        if action == "close":
            return close(conn, key, result=choice(args.get("result"), {"done", "dropped"}, "result") or "done",
                         outcome=text(args, "outcome", limit=400) or "", actor=actor, now=now)
        return reopen(conn, key, until=args.get("until"), due=args.get("due"), actor=actor, now=now)


# ---------- 每轮带给他的那一段 ----------

def _md(value: str) -> str:
    """2026-11-14 → 11-14；2026-11-14T20:00 → 11-14 20:00。"""
    return value[5:].replace("T", " ")


def _overdue(due_at: str, now: datetime) -> str:
    if len(due_at) == 10:
        days = (now.date() - date.fromisoformat(due_at)).days
        return "就是今天" if days == 0 else f"已过 {days} 天"
    minutes = int((now.replace(tzinfo=None) - datetime.fromisoformat(due_at)).total_seconds() // 60)
    if minutes < 60:
        return f"已过 {max(minutes, 0)} 分钟"
    return f"已过 {minutes // 60} 小时" if minutes < 48 * 60 else f"已过 {minutes // 1440} 天"


def block(conn: sqlite3.Connection, now: datetime | None = None) -> str:
    """每轮放在召回卡片后面的那段；没有开着的条目返回空串。"""
    now = _now(now)
    rows = conn.execute("SELECT * FROM carry WHERE status='open' ORDER BY created_at, id").fetchall()
    if not rows:
        return ""
    local, today = _local(now), now.date()
    notes = sorted((r for r in rows if r["kind"] == "note" and r["until"] >= today.isoformat()), key=lambda r: r["until"])
    promises = sorted((r for r in rows if r["kind"] == "promise"), key=lambda r: r["due_at"])
    due = [r for r in promises if r["due_at"] <= local]
    later = [r for r in promises if r["due_at"] > local]
    concerns = [r for r in rows if r["kind"] == "concern"]
    out = ["[随身的事] 你自己记的和她在记忆页加的，只有你看得到。自然地用，不要逐条念给她听；"
           "有变化就用 keep_in_mind 改（#后面是 id）。"]
    if due:
        out.append("到点了，你答应过的（这一轮自然地做到；做到了 close，做不到也跟她说一声）：")
        out += [f"- #{r['id']} {r['text']}（约的是 {_md(r['due_at'])}，{_overdue(r['due_at'], now)}）" for r in due]
    if notes:
        out.append("这几天的情况（到期自动撤；她说没事了、情况变了就摘掉或改）：")
        out += [f"- #{r['id']} {r['text']}（带到 {_md(r['until'])}）" for r in notes]
    if concerns:
        out.append("你挂念的事（时机合适问一句，问了标 asked；有下文了 close 并写后来怎样；她没接话就先放着，别追着问）：")
        for r in concerns:
            days = (now - datetime.fromisoformat(r["created_at"])).days
            if not r["asked"]:
                state = f"还没问过，记了 {days} 天" if days else "还没问过"
            else:
                since = (now - datetime.fromisoformat(r["asked_at"])).days
                state = f"问过 {r['asked']} 次，" + ("刚问过，先等她说" if since < JUST_ASKED_DAYS else f"上次是 {since} 天前")
            out.append(f"- #{r['id']} {r['text']}（{state}）")
    if later:
        out.append("还没到点的约定：")
        out += [f"- #{r['id']} {r['text']}（{_md(r['due_at'])}）" for r in later]
    return "\n".join(out) if len(out) > 1 else ""


class CarryFeature:
    """接在 turns.RecallHooks 上（Feature）：每轮把开着的条目带给他。只读库，过期的顺手收起来。"""
    name = "carry"

    def __init__(self, path, *, clock=None):
        self.path, self.clock = path, clock
        self.last = 0

    def _text(self) -> str:
        now = self.clock() if self.clock else None
        with store.reading(self.path) as conn:
            stale = needs_sweep(conn, now)
        if stale:
            with store.transaction(self.path) as conn:
                sweep(conn, now)
        with store.reading(self.path) as conn:
            return block(conn, now)

    async def prepare(self, session: str, round_no: int, query: str, messages: list) -> tuple[str, dict]:
        import asyncio
        out = await asyncio.to_thread(self._text)
        self.last = out.count("\n- ")
        return out, {"lines": self.last}

    def delivered(self, session: str, round_no: int, receipt: dict) -> None:
        return None

    async def after_reply(self, session: str, round_no: int, query: str, reply: str, messages: list) -> None:
        return None

    def health(self) -> dict:
        with store.reading(self.path) as conn:
            counts = dict(conn.execute("SELECT kind, count(*) FROM carry WHERE status='open' GROUP BY kind"))
        return {"status": "on", **counts}
