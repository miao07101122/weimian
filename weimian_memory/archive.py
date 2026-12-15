"""存原话：每轮最终回复成功后，把她这句话和最终回复各存一行（raw_messages），整理 Event、核对原话、看前后聊天都读它。

规则：
- 同一句话（turns.turn_key）只存一次；重试、工具循环不重复存。
- 重 roll：同一句话换了新回复，旧回复标 superseded（整理时不用）；已经被写进 Event 证据的旧回复不动。
- 自由活动：她那一侧只存一行"（{名字}自主唤醒，MM-DD HH:MM）"，完整的唤醒提示不存。
- 她的话去掉客户端自动带的部分（召回卡片、时间、世界书），附件链接留着。
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import rawindex, store
from .recall import clean, text_of

SOURCE = "weimian_chat"
BEIJING = timezone(timedelta(hours=8))
WAKE_TIME = re.compile(r"现在是\s*(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})")


def wake_stub(text: str, ai_name: str = "", now: datetime | None = None) -> str:
    """自由活动的唤醒提示只留一行。提示里有时间用提示里的，没有用现在（北京时间）。"""
    who = ai_name or "AI"
    match = WAKE_TIME.search(text or "")
    if match:
        _, month, day, hour, minute = match.groups()
    else:
        t = (now or datetime.now(BEIJING)).astimezone(BEIJING)
        month, day, hour, minute = (f"{v:02d}" for v in (t.month, t.day, t.hour, t.minute))
    return f"（{who}自主唤醒，{month}-{day} {hour}:{minute}）"


def user_text(message: dict) -> str:
    """她这句话里真正是她说的部分（附件链接留着，整理时会换成"带了附件"）。"""
    return clean(text_of(message.get("content")), keep_links=True)


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


INNER_VOICE = re.compile(r"<inner_voice>[\s\S]*?(?:</inner_voice>|$)", re.IGNORECASE)


def spoken(reply: str) -> str:
    """回复里真正说出口的部分：心声（<inner_voice>）是没说出口的，不进原话。"""
    return INNER_VOICE.sub("", reply or "").strip()


def record(path: Path, session: str, turn: str, user: str, reply: str, *, reroll: bool = False,
           autonomy: bool = False, received: float | None = None, now: float | None = None,
           earlier: list[tuple[str, str]] | None = None) -> dict:
    """存这一轮。返回 {"user": 新存的行 id 或 None, "assistant": …, "superseded": [被替换的旧回复 id], "earlier": [...]}。

    earlier：她在这句之前连着发的几条（还没等到回复），[(turn_key, 文字), …] 按先后；每条单独存一行，
    时间排在这句前面（Home 不带每条的时间，只保证顺序）。
    """
    out: dict = {"user": None, "assistant": None, "superseded": [], "earlier": []}
    user, reply = (user or "").strip(), (reply or "").strip()
    if not (session and turn and user and reply):
        return out
    now = now if now is not None else datetime.now(timezone.utc).timestamp()
    received = min(received if received is not None else now, now)
    user_key = f"{turn}:user"
    reply_key = f"{turn}:assistant:{hashlib.sha256(reply.encode()).hexdigest()}"
    with store.transaction(path) as conn:
        def exists(key: str):
            return conn.execute("SELECT id FROM raw_messages WHERE source=? AND session=? AND message_id=?",
                                (SOURCE, session, key)).fetchone()

        def insert(role: str, text: str, ts: float, key: str, extra: dict) -> int:
            return conn.execute(
                "INSERT INTO raw_messages (session, role, text, at, ts, source, message_id, extra) VALUES (?,?,?,?,?,?,?,?)",
                (session, role, text, _iso(ts), ts, SOURCE, key, store.dumps(extra))).lastrowid

        pending = [(k, t.strip()) for k, t in (earlier or []) if t and t.strip()]
        for n, (key, text) in enumerate(pending):
            if not exists(f"{key}:user"):
                out["earlier"].append(insert("user", text, received - (len(pending) - n), f"{key}:user",
                                             {"timestamp_source": "received", "burst": True}))
        if not exists(user_key):
            extra = {"timestamp_source": "received"}
            if autonomy:
                extra["weimian_wake_stub"] = True
            out["user"] = insert("user", user, received, user_key, extra)
        def replace_older(keep: int) -> None:
            """重 roll：这句话别的回复都标 superseded（已写进 Event 证据的不动），只留 keep。"""
            old = conn.execute(
                "SELECT id FROM raw_messages WHERE source=? AND session=? AND role='assistant' AND message_id LIKE ? "
                "AND id<>? AND coalesce(json_extract(extra, '$.superseded'), 0) != 1 "
                "AND id NOT IN (SELECT raw_id FROM evidence WHERE raw_id IS NOT NULL)",
                (SOURCE, session, turn + ":assistant:%", keep)).fetchall()
            for (raw_id,) in old:
                conn.execute("UPDATE raw_messages SET extra=json_set(extra, '$.superseded', json('true')) WHERE id=?",
                             (raw_id,))
                out["superseded"].append(raw_id)

        found = exists(reply_key)
        if found:
            # 12-02：重 roll 回到以前出过的同一版回复（同样的字）。以前这里直接返回：这版身上的 superseded
            # 没去掉、后来那版也没标掉，整理读到的是被撤销的那版。现在这版恢复成保留的，别的版照常标掉。
            if reroll:
                conn.execute("UPDATE raw_messages SET extra=json_remove(extra, '$.superseded') WHERE id=?", (found[0],))
                replace_older(found[0])
            rawindex.index_ids(conn, [out["user"], *out["earlier"]])
            return out
        out["assistant"] = insert("assistant", reply, max(now, received), reply_key,
                                  {"timestamp_source": "response_completed"})
        if reroll:
            replace_older(out["assistant"])
        rawindex.index_ids(conn, [out["user"], out["assistant"], *out["earlier"]])   # 原话关键词索引，同一个事务
    return out
