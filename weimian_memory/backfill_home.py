"""把 Home 聊天库里她发过、但记忆库原话里没有的消息补进 raw_messages（只增不改不删，可重复跑）。

起因（11-12）：存原话一直只存每轮最后一条 user 消息，她连发几条时前面的都没进底账，整理出来的事件和她的原话有出入。
Home 的 messages 表是全的，按"文字相同、时间挨着"对上已有的行，对不上的补一行（source=home_backfill，时间用 Home 的 created_at）。

用法：python -m weimian_memory.backfill_home <home库> <记忆库> <home会话id> <记忆库session> [--apply]
"""
from __future__ import annotations

import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from . import store

SOURCE = "home_backfill"
BEFORE, AFTER = 120, 3600        # 记忆库那行的时间（收到请求时）比 Home 的发送时间晚一点，回复排队时可能晚更多
BEIJING = timezone(timedelta(hours=8))


def missing(home: sqlite3.Connection, mem: sqlite3.Connection, conversation: str, session: str) -> tuple[list, Counter]:
    start = mem.execute("SELECT min(ts) FROM raw_messages WHERE session=?", (session,)).fetchone()[0]
    stats: Counter = Counter()
    if start is None:
        return [], stats
    have: dict[str, list] = defaultdict(list)
    for rid, text, ts, key in mem.execute(
            "SELECT id, text, ts, message_id FROM raw_messages WHERE session=? AND role='user' ORDER BY ts, id", (session,)):
        text = text.strip()
        have[text].append([ts, False])
        if text.startswith("[引用:") and "\n" in text:          # 带引用的：引用那行后面才是她这句
            have[text.split("\n", 1)[1].strip()].append(have[text][-1])
    done = {r[0] for r in mem.execute("SELECT message_id FROM raw_messages WHERE session=? AND source=?", (session, SOURCE))}
    out = []
    for mid, content, ts in home.execute(
            "SELECT id, content, created_at FROM messages WHERE conversation_id=? AND role='user' AND status='complete' "
            "AND created_at>=? ORDER BY created_at, rowid", (conversation, start - BEFORE)):
        text = (content or "").strip()
        month = f"{datetime.fromtimestamp(ts, BEIJING):%Y-%m}"
        if not text:
            continue
        if f"home:{mid}" in done:
            stats[month + " 已补过"] += 1
            continue
        hit = next((c for c in have.get(text, ()) if not c[1] and ts - BEFORE <= c[0] <= ts + AFTER), None)
        if hit:
            hit[1] = True
            stats[month + " 已有"] += 1
        else:
            stats[month + " 要补"] += 1
            out.append((mid, text, float(ts)))
    return out, stats


def apply(path, session: str, rows: list) -> int:
    with store.transaction(path) as conn:
        for mid, text, ts in rows:
            conn.execute("INSERT INTO raw_messages (session, role, text, at, ts, source, message_id, extra) VALUES (?,?,?,?,?,?,?,?)",
                         (session, "user", text, datetime.fromtimestamp(ts, timezone.utc).isoformat(), ts, SOURCE, f"home:{mid}",
                          store.dumps({"timestamp_source": "home_created_at", "burst": True})))
    return len(rows)


def main(argv: list[str]) -> None:
    home_path, mem_path, conversation, session = argv[:4]
    home = sqlite3.connect(f"file:{home_path}?mode=ro", uri=True)
    with store.reading(mem_path) as mem:
        rows, stats = missing(home, mem, conversation, session)
    for key in sorted(stats):
        print(key, stats[key])
    if "--apply" in argv:
        print("补了", apply(mem_path, session, rows), "条")
    else:
        print("要补", len(rows), "条（没写库，加 --apply 才写）")


if __name__ == "__main__":
    main(sys.argv[1:])
