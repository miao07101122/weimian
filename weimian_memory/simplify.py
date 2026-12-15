"""11-22 精简记忆系统的一次性迁移：去掉事件层、标签合一。可重复跑（做过的不再做），默认 dry-run。

范围：除认知外合标签；标记只留随身+收藏；去掉事件层，Event 迁到 Scene/待处理，旧表留档不删。

做什么：
1. 已经写成 Scene 的 Event：把 Event 绑的原话证据复制到那条 Scene 上（原话证据从此挂在 Scene 自己身上），
   Event 挂的线索也挂到 Scene 上；
2. 还没写成 Scene、没被跳过的有效 Event（待选、已选入）：变成「待处理」的记忆稿（drafts，origin=event-migration），
   等他检查、补情绪和感受后再存；被跳过的也进 drafts，直接标 rejected（原因写沉淀时跳过），记忆页看得到；
3. 标签合一：Scene 的里程碑（milestone）并进 cues（想起它的说法），milestone 清空；importance 不再用（列留着）；
4. 旧 Event 行、mailbox 表一条不删、不改，留档（kind='event' 的行搜索/召回/记忆页都不再给）。
做完在 meta 记 simplify_20261122。

用法：python -m weimian_memory.simplify --db 库 [--apply]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import drafts, memories, store, threads

MARK = "simplify_20261122"
ACTOR = "simplify-20261122"


def plan(conn) -> dict:
    covered = {}
    for eid, sid in conn.execute("SELECT source_event_id, id FROM memories WHERE kind='scene' AND source_event_id IS NOT NULL "
                                 "AND source_event_id IN (SELECT id FROM memories WHERE kind='event')"):
        covered.setdefault(eid, sid)
    for eid, sid in conn.execute("SELECT x.event_id, x.scene_id FROM mailbox x JOIN memories s ON s.id=x.scene_id "
                                 "WHERE x.status='completed'"):
        covered.setdefault(eid, sid)
    box = {r[0]: r[1] for r in conn.execute("SELECT event_id, status FROM mailbox")}
    done = {r[0] for r in conn.execute("SELECT source_event_id FROM drafts WHERE source_event_id!=''")}
    pending, rejected = [], []
    for r in conn.execute("SELECT id FROM memories WHERE kind='event' AND status='active' ORDER BY created_at, id"):
        eid = r[0]
        if eid in covered or eid in done:
            continue
        (rejected if box.get(eid) == "removed" else pending).append(eid)
    milestones = conn.execute("SELECT id FROM memories WHERE kind='scene' AND milestone!=''").fetchall()
    return {"covered": covered, "pending": pending, "rejected": rejected, "milestones": [m[0] for m in milestones]}


def copy_evidence(conn, event_id: str, scene_id: str) -> int:
    have = {r[0] for r in conn.execute("SELECT raw_id FROM evidence WHERE memory_id=? AND raw_id IS NOT NULL", (scene_id,))}
    n = 0
    for e in conn.execute("SELECT * FROM evidence WHERE memory_id=? AND active=1 ORDER BY ts, id", (event_id,)).fetchall():
        if e["raw_id"] is not None and e["raw_id"] in have:
            continue
        conn.execute("INSERT OR IGNORE INTO evidence (id, memory_id, role, text, at, ts, session, message_id, raw_id, active) "
                     "VALUES (?,?,?,?,?,?,?,?,?,1)", (f"from-event:{e['id']}:{scene_id}"[:120], scene_id, e["role"], e["text"],
                                                       e["at"], e["ts"], e["session"], e["message_id"], e["raw_id"]))
        have.add(e["raw_id"])
        n += 1
    return n


def to_draft(conn, event_id: str, *, rejected: bool) -> str:
    row = conn.execute("SELECT * FROM memories WHERE id=?", (event_id,)).fetchone()
    extra = json.loads(row["extra"] or "{}")
    raw = [r[0] for r in conn.execute("SELECT raw_id FROM evidence WHERE memory_id=? AND active=1 AND raw_id IS NOT NULL "
                                      "ORDER BY ts, id", (event_id,))]
    trail = [{"name": n, "note": ""} for n in threads.of_memories(conn, [event_id]).get(event_id, [])]
    did = drafts.insert(conn, title=row["title"], body=row["body"], date=row["date"], raw_ids=raw, threads_=trail,
                        started_at=str(extra.get("source_started_at") or ""), ended_at=str(extra.get("source_ended_at") or ""),
                        segment=str(extra.get("organized_from") or ""), origin="event-migration", source_event_id=event_id,
                        extra={"importance": row["importance"], "event_origin": row["origin"]})
    if rejected:
        conn.execute("UPDATE drafts SET status='rejected', reason='沉淀时跳过了（从旧事件层迁来）', actor=? WHERE id=?",
                     (ACTOR, did))
    return did


def apply(conn, p: dict) -> dict:
    out = {"evidence_copied": 0, "threads_moved": 0, "drafts_pending": 0, "drafts_rejected": 0, "milestones_merged": 0}
    for eid, sid in p["covered"].items():
        out["evidence_copied"] += copy_evidence(conn, eid, sid)
        names = threads.of_memories(conn, [eid]).get(eid, [])
        have = threads.of_memories(conn, [sid]).get(sid, [])
        add = [{"name": n, "note": ""} for n in names if n not in have][:max(0, threads.PER_MEMORY - len(have))]
        if add:
            threads.attach(conn, sid, add, origin=ACTOR)
            out["threads_moved"] += len(add)
    for eid in p["pending"]:
        to_draft(conn, eid, rejected=False)
        out["drafts_pending"] += 1
    for eid in p["rejected"]:
        to_draft(conn, eid, rejected=True)
        out["drafts_rejected"] += 1
    for sid in p["milestones"]:
        row = conn.execute("SELECT cues, milestone FROM memories WHERE id=?", (sid,)).fetchone()
        cues = list(dict.fromkeys(json.loads(row["cues"]) + [row["milestone"]]))
        memories.update(conn, sid, {"cues": cues, "milestone": ""}, reason="标签合一：里程碑并进想起它的说法", actor=ACTOR)
        out["milestones_merged"] += 1
    conn.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (MARK, store.dumps({"at": store.now(), **out})))
    return out


def migrate(path) -> dict:
    """测试和新导入的库用：直接做完迁移（做过的不再做）。"""
    with store.transaction(path) as conn:
        return apply(conn, plan(conn))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="去掉事件层、标签合一（默认只看不改）")
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    store.init(args.db)
    with store.reading(args.db) as conn:
        p = plan(conn)
    summary = {"covered_events": len(p["covered"]), "to_pending_drafts": len(p["pending"]),
               "to_rejected_drafts": len(p["rejected"]), "milestones": len(p["milestones"])}
    if not args.apply:
        print(json.dumps({"dry_run": True, **summary}, ensure_ascii=False))
        return 0
    with store.transaction(args.db) as conn:
        out = apply(conn, p)
    print(json.dumps({"applied": True, **summary, **out}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
