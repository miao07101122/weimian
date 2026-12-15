"""重新整理之后：逐条对比旧 Event 和新 Event，决定哪些旧的能删。默认只读出报告；--delete 才删（删之前另外备份）。

对比通过 = 旧 Event 的原话都还在原话库里 + 新 Event 把旧的原话覆盖全了（被重整那部分） + 新的对应条目不再有
mixed / split / quote / number / thread 问题。
- 通过、且没被 Scene 引用（source_event_id / mailbox completed）→ 可删；
- 通过、但被 Scene 引用 → 只留 outdated，不删（Scene 不断来源）；
- 没通过或没有新对应 → 保留（改回 active？不：仍是 outdated 也搜得到；报告里列出来等她定）。
删一条 Event：memories 行和它的 evidence / quotes / relations / thread_entries / mailbox / aliases / memory_terms / vectors /
vector_state / vector_pending / revisions / hits / memory_images 一起删。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from . import badscan

CHECK = ("mixed", "split", "quote", "number", "thread")
DEPENDENT = [("evidence", "memory_id"), ("quotes", "memory_id"), ("relations", "a"), ("relations", "b"),
             ("thread_entries", "memory_id"), ("mailbox", "event_id"), ("aliases", "memory_id"),
             ("memory_terms", "memory_id"), ("vectors", "memory_id"), ("vector_state", "memory_id"),
             ("vector_pending", "memory_id"), ("revisions", "memory_id"), ("hits", "memory_id"),
             ("memory_images", "memory_id"), ("said_scan", "scene_id")]


def compare(conn: sqlite3.Connection, old_ids: list[str], new_ids: list[str]) -> list[dict]:
    conn.row_factory = sqlite3.Row
    findings = {f.id: f for f in badscan.scan(conn, kinds=("event",))}
    old_problems = {}
    raw_of = {}
    for mid in set(old_ids) | set(new_ids):
        raw_of[mid] = {r[0] for r in conn.execute("SELECT raw_id FROM evidence WHERE memory_id=? AND raw_id IS NOT NULL", (mid,))}
        if mid.startswith("draft_"):      # 11-22 起重新整理写出的是待处理的稿（drafts），原话在 raw_ids 里；稿子由他检查，不再 badscan
            got = conn.execute("SELECT raw_ids FROM drafts WHERE id=?", (mid,)).fetchone()
            raw_of[mid] = set(json.loads(got[0])) if got else set()
    exists = {r[0] for r in conn.execute("SELECT id FROM raw_messages")}
    out = []
    for oid in old_ids:
        row = conn.execute("SELECT id, title, status FROM memories WHERE id=?", (oid,)).fetchone()
        if row is None:
            continue
        olds = raw_of.get(oid, set())
        news = [n for n in new_ids if raw_of.get(n, set()) & olds]
        covered = set().union(*(raw_of[n] for n in news)) if news else set()
        missing_raw = olds - exists
        # 旧原话里有些本来就是寒暄/不值得记（整理会故意不收），要求覆盖 ≥80%
        share = len(olds & covered) / len(olds) if olds else 0
        problems = {n: sorted(set(findings[n].codes) & set(CHECK)) for n in news if n in findings}
        problems = {k: v for k, v in problems.items() if v}
        # 新版彼此之间还被判"拆成多条"的（共用原话），也算没修好
        scene = conn.execute("SELECT id FROM memories WHERE source_event_id=? UNION SELECT scene_id FROM mailbox "
                             "WHERE event_id=? AND status='completed' AND scene_id IS NOT NULL", (oid, oid)).fetchone()
        reasons = []
        if not news:
            reasons.append("没有新对应（这段整理失败、没轮到，或模型认为不值得记）")
        if missing_raw:
            reasons.append(f"有 {len(missing_raw)} 条原话在原话库里找不到")
        if news and share < 0.8:
            reasons.append(f"新版只覆盖了旧原话的 {share:.0%}")
        if problems:
            reasons.append("新版还有问题：" + "；".join(f"{k}[{'/'.join(v)}]" for k, v in problems.items()))
        passed = not reasons
        out.append({"old": oid, "title": row["title"], "status": row["status"], "new": news,
                    "new_titles": [(conn.execute("SELECT title FROM memories WHERE id=?", (n,)).fetchone()
                                    or conn.execute("SELECT title FROM drafts WHERE id=?", (n,)).fetchone())[0] for n in news],
                    "share": round(share, 2), "passed": passed, "reasons": reasons, "scene": scene[0] if scene else None,
                    "action": ("delete" if passed and not scene else "keep_outdated" if passed else "keep")})
    return out


def delete(conn: sqlite3.Connection, ids: list[str]) -> int:
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    n = 0
    for mid in ids:
        row = conn.execute("SELECT kind, status FROM memories WHERE id=?", (mid,)).fetchone()
        if row is None or row[0] != "event" or row[1] != "outdated":
            continue          # 只删已经标了 outdated 的 Event
        for table, col in DEPENDENT:
            if table in tables:
                conn.execute(f"DELETE FROM {table} WHERE {col}=?", (mid,))
        conn.execute("DELETE FROM memories WHERE id=?", (mid,))
        n += 1
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("db", type=Path)
    ap.add_argument("result", type=Path, help="rescan --apply 的 --result JSON")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--delete", action="store_true")
    args = ap.parse_args(argv)
    res = json.loads(args.result.read_text(encoding="utf-8"))
    old = res["old_events"]
    with sqlite3.connect(f"file:{args.db}?mode=ro", uri=True) as conn:
        rows = compare(conn, old, res["new"])
    args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    dels = [r["old"] for r in rows if r["action"] == "delete"]
    print(json.dumps({"compared": len(rows), "delete": len(dels),
                      "keep_outdated": sum(r["action"] == "keep_outdated" for r in rows),
                      "keep": sum(r["action"] == "keep" for r in rows)}, ensure_ascii=False))
    if args.delete and dels:
        from . import rescan, store
        from datetime import datetime, timezone
        saved = rescan.backup(args.db, datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"), args.db.parent.parent,
                              tag="before-rescan-delete")
        with store.transaction(args.db) as conn:
            n = delete(conn, dels)
        print(json.dumps({"backup": str(saved), "deleted": n}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
