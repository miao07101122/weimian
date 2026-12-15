"""按 badscan 扫出来的有问题的 Event 重新整理。默认 dry-run（只读，只列要重跑的段和估算），--apply 才写库。

真跑时：
1. 先把整个库备份到 <库>.before-rescan-<时间>.sqlite3（sqlite backup，不停服务也一致）；
2. 旧的有问题的 Event 标成 outdated（不删；revision 留一版，原因写「重新整理」）；它们原来那段的 organize_segments 行
   改名成 "<段id>#before-rescan-…" 保留，不然 organize 会认为这段做过了跳过；
3. 每段调一次整理逻辑（默认 organize.organize，即 main 上 60e4f2a 修好后的版本，接口见 /tmp/fix-organize-notes.md），
   新的是待处理的记忆稿（drafts，11-22 去掉事件层后），等他检查，不覆盖旧记忆；新旧之间连一条 relations(旧 → 新, continues)。
Scene 不在这里重写：有问题的 Scene 等新 Event 选入后照常写成 Scene。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable

from . import badscan, memories, organize, store

ACTOR = "rescan-20261122"
Organizer = Callable[..., Awaitable[organize.Result]]


def bad_events(conn, ids: list[str] | None = None) -> list[str]:
    """要重新整理的 Event：给了 ids 就用 ids，否则用 badscan 扫出来、有绑定原话的有效 Event。"""
    if ids:
        return ids
    return [f.id for f in badscan.scan(conn, kinds=("event",)) if f.chats]


def plan(conn, event_ids: list[str], sessions: list[str] | None = None) -> list[organize.Segment]:
    """这些 Event 的原话落在哪些段（按整理的切段规则重新切），去重、按时间排。"""
    conn.row_factory = sqlite3.Row
    marks = ",".join("?" * len(event_ids)) or "''"
    rows = conn.execute(f"SELECT memory_id, raw_id, ts, session FROM evidence WHERE active=1 AND raw_id IS NOT NULL "
                        f"AND memory_id IN ({marks})", event_ids).fetchall()
    if not rows:
        return []
    raw_ids = {r["raw_id"] for r in rows}
    sess = sessions or sorted({r["session"] for r in rows})
    lo, hi = min(r["ts"] for r in rows), max(r["ts"] for r in rows)
    msgs = organize.load(conn, sess, lo - 6 * 3600, hi + 6 * 3600)
    segs = [s for s in organize.segments(msgs) if any(m.id in raw_ids for m in s.messages)]
    # 同一段里别的好 Event 已经记了的原话不再给模型，免得重写出重复的（只重整有问题的那部分）
    keep = {r[0] for r in conn.execute(
        f"SELECT e.raw_id FROM evidence e JOIN memories m ON m.id=e.memory_id WHERE m.kind='event' AND m.status='active' "
        f"AND e.active=1 AND e.raw_id IS NOT NULL AND m.id NOT IN ({marks})", event_ids)}
    out = []
    for s in segs:
        ms = [m for m in s.messages if m.id not in keep or m.id in raw_ids]
        if ms:
            out.append(organize.Segment(s.session, ms))
    return sorted({s.id: s for s in out}.values(), key=lambda s: s.messages[0].ts)


def estimate(segs: list[organize.Segment]) -> dict:
    rules = len(organize.RULES)
    chars = sum(min(s.chars, organize.SEGMENT_CHARS) for s in segs)
    calls = len(segs) + round(len(segs) * 0.2)
    return {"segments": len(segs), "calls": calls, "input_tokens": int(calls * (rules + 1500) + chars * 1.2),
            "output_tokens": calls * 1500}


def backup(db: Path, stamp: str, backup_dir: Path | None = None, tag: str = "before-rescan") -> Path:
    target = (backup_dir or db.parent) / f"{db.stem}.{tag}-{stamp}.sqlite3"
    if target.exists():
        raise FileExistsError(f"备份文件已存在：{target}")
    with store.reading(db) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
    with sqlite3.connect(f"file:{target}?mode=ro", uri=True) as check:
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("备份校验没过")
    return target


def retire(db: Path, event_ids: list[str], segs: list[organize.Segment], stamp: str) -> list[str]:
    """旧 Event 标 outdated（只动 active 的），旧段记录改名保留。返回实际标掉的。"""
    done = []
    with store.transaction(db) as conn:
        for mid in event_ids:
            row = conn.execute("SELECT status, kind FROM memories WHERE id=?", (mid,)).fetchone()
            if row is None or row["kind"] != "event" or row["status"] != "active":
                continue
            memories.update(conn, mid, {"status": "outdated"}, reason="重新整理（badscan 扫出有问题）：新版在待选里",
                            actor=ACTOR)
            done.append(mid)
        for s in segs:
            conn.execute("UPDATE OR IGNORE organize_segments SET id=id || ? WHERE id=?", (f"#before-rescan-{stamp}", s.id))
    return done


def link(db: Path, old: list[str], new: list[str], segs_old: dict[str, set[int]], segs_new: dict[str, set[int]]) -> None:
    """新旧共用原话的连起来，方便在记忆页对照。"""
    with store.transaction(db) as conn:
        for a in old:
            for b in new:
                if segs_old.get(a, set()) & segs_new.get(b, set()):
                    memories.link(conn, a, b, "continues", "重新整理的新版（待选）", ACTOR)


def raw_of(db: Path, ids: list[str]) -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    with store.reading(db) as conn:
        marks = ",".join("?" * len(ids)) or "''"
        for r in conn.execute(f"SELECT memory_id, raw_id FROM evidence WHERE memory_id IN ({marks})", ids):
            out.setdefault(r[0], set()).add(r[1])
        for r in conn.execute(f"SELECT id, raw_ids FROM drafts WHERE id IN ({marks})", ids):   # 11-22 起新版是待处理的稿
            out.setdefault(r[0], set()).update(json.loads(r[1]))
    return out


class Budget:
    """包一层模型：数调用次数和 token。超过上限就不再发（抛 LLMError，整理会记这段 failed），apply 看到 stopped 就停。"""

    def __init__(self, inner, *, max_calls: int, max_tokens: int):
        self.inner, self.max_calls, self.max_tokens = inner, max_calls, max_tokens
        self.calls, self.tokens, self.stopped = 0, 0, ""

    @property
    def model(self):
        return getattr(self.inner, "model", "")

    def __bool__(self):
        return bool(self.inner)

    async def complete(self, purpose, system, user, **kw):
        from .llm import LLMError
        if self.calls >= self.max_calls:
            self.stopped = f"调用到了上限 {self.max_calls} 次"
        elif self.tokens >= self.max_tokens:
            self.stopped = f"token 到了上限 {self.max_tokens}"
        if self.stopped:
            raise LLMError(self.stopped)
        self.calls += 1
        reply = await self.inner.complete(purpose, system, user, **kw)
        u = reply.usage or {}
        self.tokens += sum(int(u.get(k) or 0) for k in ("input", "output", "cache_read", "cache_write"))
        return reply


def owners(conn, event_ids: list[str]) -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    marks = ",".join("?" * len(event_ids)) or "''"
    for r in conn.execute(f"SELECT memory_id, raw_id FROM evidence WHERE raw_id IS NOT NULL AND memory_id IN ({marks})", event_ids):
        out.setdefault(r[0], set()).add(r[1])
    return out


async def apply(db: Path, llm, event_ids: list[str], segs: list[organize.Segment], *, names: dict | None = None,
                organizer: Organizer = organize.organize, stamp: str | None = None, backup_dir: Path | None = None,
                max_calls: int = 180, max_tokens: int = 1_500_000, max_fail_streak: int = 3) -> dict:
    """真跑。organizer 默认 organize.organize（修好后的版本）；测试里换成假的。
    一段一段来：轮到哪段，才把原话落在这段的旧 Event 标 outdated；中途停下，没轮到的旧 Event 保持原样。"""
    if not llm:
        raise RuntimeError("没有可用的整理模型（整理在 task-models 里停用了）；真跑要她点名同意后显式给模型")
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    saved = backup(db, stamp, backup_dir)
    budget = llm if isinstance(llm, Budget) else Budget(llm, max_calls=max_calls, max_tokens=max_tokens)
    with store.reading(db) as conn:
        old_raw = owners(conn, event_ids)
    out = {"backup": str(saved), "outdated": [], "new": [], "failed": [], "done_segments": 0, "stopped": "",
           "left_segments": []}
    streak = 0
    for i, seg in enumerate(segs):
        if budget.stopped or streak >= max_fail_streak:
            out["stopped"] = budget.stopped or f"连续失败 {streak} 次"
            out["left_segments"] = [s.id for s in segs[i:]]
            break
        ids = {m.id for m in seg.messages}
        out["outdated"] += retire(db, [e for e in event_ids if old_raw.get(e, set()) & ids], [seg], stamp)
        got = await organizer(db, seg, budget, names=names, retry=True)
        if got.status == "failed" and budget.stopped:
            # 这段因为额度没发出去：记录改回可重跑，算没做
            out["stopped"] = budget.stopped
            out["left_segments"] = [s.id for s in segs[i:]]
            break
        out["new"] += got.events
        out["done_segments"] += 1
        if got.status == "failed":
            streak += 1
            out["failed"].append({"segment": seg.id, "error": got.error[:120]})
        else:
            streak = 0
    else:
        if streak >= max_fail_streak:
            out["stopped"] = f"连续失败 {streak} 次"
    out["calls"], out["tokens"] = budget.calls, budget.tokens
    link(db, out["outdated"], out["new"], old_raw, raw_of(db, out["new"]))
    out["old_drafts_rejected"], out["tagged"] = settle(db, out["outdated"], out["new"], old_raw, raw_of(db, out["new"]))
    return out


def settle(db: Path, old: list[str], new: list[str], segs_old: dict[str, set[int]], segs_new: dict[str, set[int]]):
    """11-22 精简后旧 Event 只留档，真正在用的是它迁出来的待处理稿（origin=event-migration）或已写成的 Scene。
    重整出了新稿：旧的待处理稿标 rejected（不删，原因写新稿 id），免得待处理里一件事两份；
    新稿 extra 里记 rescan_of（旧 Event）和 scene_id（旧 Event 已写成的 Scene），他检查时用 replace/merge 指向它。"""
    rejected, tagged = 0, 0
    with store.transaction(db) as conn:
        for a in old:
            mine = [b for b in new if segs_old.get(a, set()) & segs_new.get(b, set())]
            if not mine:
                continue
            scene = conn.execute("SELECT id FROM memories WHERE kind='scene' AND status='active' AND source_event_id=? "
                                 "ORDER BY created_at LIMIT 1", (a,)).fetchone()
            if scene is None:
                scene = conn.execute("SELECT scene_id AS id FROM drafts WHERE source_event_id=? AND scene_id!='' LIMIT 1",
                                     (a,)).fetchone()
            for b in mine:
                row = conn.execute("SELECT extra FROM drafts WHERE id=?", (b,)).fetchone()
                if row is None:
                    continue
                extra = json.loads(row["extra"] or "{}")
                extra.setdefault("rescan_of", [])
                if a not in extra["rescan_of"]:
                    extra["rescan_of"].append(a)
                if scene is not None and scene["id"]:
                    extra.setdefault("scene_ids", [])
                    if scene["id"] not in extra["scene_ids"]:
                        extra["scene_ids"].append(scene["id"])
                conn.execute("UPDATE drafts SET extra=? WHERE id=?", (store.dumps(extra), b))
                tagged += 1
            note = "重新整理（badscan 扫出有问题），新版是待处理稿 " + "、".join(mine)
            rejected += conn.execute("UPDATE drafts SET status='rejected', reason=?, actor=?, revision=revision+1, updated_at=? "
                                     "WHERE source_event_id=? AND status='pending'",
                                     (note[:300], ACTOR, store.now(), a)).rowcount
    return rejected, tagged


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("db", type=Path)
    ap.add_argument("--ids", nargs="*", help="只重整这些 Event（默认用 badscan 扫出来的）")
    ap.add_argument("--apply", action="store_true", help="真跑：备份→旧的标 outdated→调模型写新的到待选")
    ap.add_argument("--report", type=Path, help="dry-run 时顺便写有问题清单（Markdown）")
    ap.add_argument("--model", help="指定整理模型名（不给就按 task-models 里的 organize）")
    ap.add_argument("--backup-dir", type=Path)
    ap.add_argument("--max-calls", type=int, default=180)
    ap.add_argument("--max-tokens", type=int, default=1_500_000)
    ap.add_argument("--result", type=Path, help="真跑结果写成 JSON")
    args = ap.parse_args(argv)
    with closing_ro(args.db) as conn:
        ids = bad_events(conn, args.ids)
        segs = plan(conn, ids)
        if args.report:
            findings = badscan.scan(conn)
            total = dict(conn.execute("SELECT kind, count(*) FROM memories WHERE status='active' GROUP BY kind").fetchall())
            args.report.write_text(badscan.report(findings, estimate(segs), db_label=str(args.db), total=total),
                                   encoding="utf-8")
    est = estimate(segs)
    print(json.dumps({"dry_run": not args.apply, "events": len(ids), **est}, ensure_ascii=False))
    for s in segs:
        print(f"  段 {s.id}  {organize.local(s.messages[0].ts):%m-%d %H:%M}~{organize.local(s.messages[-1].ts):%H:%M}"
              f"  {len(s.messages)} 条 {s.chars} 字")
    if not args.apply:
        return 0
    import os
    from . import config, llm as llm_mod, task_models
    from .models import load_custom, load_models
    settings = config.load_settings()
    models = load_models(settings.models_file)
    load_custom(settings.models_file, models)
    if args.model:
        if args.model not in models:
            raise SystemExit(f"没有这个模型：{args.model}")
        llm = llm_mod.GatewayLLM(args.db, models[args.model])
    else:
        llm = task_models.TaskLLM("organize", args.db, models, task_models.path_for(settings.models_file))
    names = {"ai_name": os.environ.get("WEIMIAN_AI_NAME", ""), "user_name": os.environ.get("WEIMIAN_USER_NAME", "")}
    got = asyncio.run(apply(args.db, llm, ids, segs, names=names, backup_dir=args.backup_dir,
                            max_calls=args.max_calls, max_tokens=args.max_tokens))
    got["old_events"] = ids
    if args.result:
        args.result.write_text(json.dumps(got, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in got.items()}, ensure_ascii=False))
    return 0


class closing_ro:
    def __init__(self, db: Path):
        self.conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row

    def __enter__(self):
        return self.conn

    def __exit__(self, *exc):
        self.conn.close()


if __name__ == "__main__":
    sys.exit(main())
