"""第 5 步评测：用新的整理方式把某几天的主私聊写成 Event，和旧系统同一天写的比。

  sudo env PYTHONPATH=. .venv/bin/python eval/eval_organize.py 2026-10-31 [2026-10-30 …]
      只估算：切成几段、要调几次模型、大概多少 token（不花钱）
  … eval_organize.py 2026-10-31 --run --model <模型名> [--max-calls 15]
      真调模型（从模型清单 WEIMIAN_MEMORY_MODELS 里选，不写死服务商），写在快照的临时副本里，不动线上

主私聊窗口取 WEIMIAN_MAIN_SESSIONS 的第一个。一天 = 北京时间 04:00 到第二天 04:00（凌晨聊的算前一天）。
比之前先把旧系统这一天的 Event 藏起来（不给新整理当"可以续接的"），比的时候再拿出来。
报告 data_private/organize_report_<日期>.md（含原文，root 600）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import eval_common as ec  # noqa: E402
from weimian_memory import organize as org  # noqa: E402
from weimian_memory import store, usage  # noqa: E402
from weimian_memory.llm import GatewayLLM, Reply  # noqa: E402
from weimian_memory.models import Model, load_models  # noqa: E402

PRIVATE = HERE.parent / "data_private"
SNAP = PRIVATE / "shadow.sqlite3"
MAIN = os.environ.get("WEIMIAN_MAIN_SESSIONS", "").split(",")[0].strip() or "main"   # 主私聊窗口 ID


def pick_model(name: str) -> Model:
    """整理用的模型：从模型清单（WEIMIAN_MEMORY_MODELS，默认 data_private/models.json）里按 --model 选。
    地址和 key 都在清单和环境变量里，不写死服务商；key 只在内存里用，不打印。"""
    if not name:
        raise SystemExit("--run 要用 --model 指定模型清单里的模型名")
    path = Path(os.environ.get("WEIMIAN_MEMORY_MODELS", "").strip() or PRIVATE / "models.json")
    models = load_models(path)
    if name not in models:
        raise SystemExit(f"模型清单 {path} 里没有可用的 {name!r}（可用：{', '.join(sorted(models)) or '无'}）")
    return models[name]


class CachedLLM:
    """模型回复按（模型, 提示）缓存在评测缓存里：重出报告、改比对方法不再花钱。"""

    def __init__(self, inner):
        self.inner, self.model, self.hits = inner, inner.model, 0
        ec.cache_db().execute("CREATE TABLE IF NOT EXISTS llm (k TEXT PRIMARY KEY, v TEXT)")

    async def complete(self, purpose, system, user, **kw):
        key = ec.key(self.inner.target.model, system, user)
        row = ec.cache_db().execute("SELECT v FROM llm WHERE k=?", (key,)).fetchone()
        if row:
            self.hits += 1
            return Reply(row[0], {})
        got = await self.inner.complete(purpose, system, user, **kw)
        ec.cache_db().execute("INSERT OR REPLACE INTO llm VALUES (?,?)", (key, got.text))
        ec.cache_db().commit()
        return got


def names() -> dict:
    return ec.names()


def window(day: str) -> tuple[float, float]:
    start = datetime.fromisoformat(day + "T04:00:00+08:00")
    return start.timestamp(), (start + timedelta(days=1)).timestamp()


def legacy_events(conn, start: float, end: float) -> dict[str, dict]:
    out = {}
    for r in conn.execute("SELECT id, title, body, status, extra FROM memories WHERE kind='event' AND origin!='organize'"):
        t = store.epoch(json.loads(r["extra"]).get("source_started_at")) or 0
        if start <= t < end:
            raws = {x[0] for x in conn.execute("SELECT raw_id FROM evidence WHERE memory_id=? AND raw_id IS NOT NULL", (r["id"],))}
            out[r["id"]] = {"title": r["title"], "body": r["body"], "status": r["status"], "raws": raws}
    return out


def ours(conn) -> dict[str, dict]:
    return {r["id"]: {"title": r["title"], "body": r["body"],
                      "raws": {x[0] for x in conn.execute("SELECT raw_id FROM evidence WHERE memory_id=?", (r["id"],))}}
            for r in conn.execute("SELECT id, title, body FROM memories WHERE origin='organize' OR id IN "
                                  "(SELECT memory_id FROM revisions WHERE actor='organize')")}


def estimate(conn, segs, who) -> dict:
    system = len(org.RULES.format(**who))
    calls = [s for s in segs if s.chars >= org.MIN_CHARS]
    chars = sum(system + len(org.prompt(s, org.candidates(conn, s, {}), who)) for s in calls)
    return {"segments": len(segs), "calls": len(calls), "input_chars": chars, "input_tokens≈": int(chars / 1.4)}


def compare(day, theirs, mine, window_raws, report: list[str]) -> dict:
    replaced = sum(1 for e in theirs.values() if e["status"] == "superseded")
    theirs = {k: e for k, e in theirs.items() if e["status"] != "superseded"}   # 只比旧系统现在有效的
    cited_s = set().union(*(e["raws"] for e in theirs.values())) if theirs else set()
    cited_n = set().union(*(e["raws"] for e in mine.values())) if mine else set()
    cited_n &= window_raws | cited_n
    best = {}
    for k, e in mine.items():
        scored = [(len(e["raws"] & s["raws"]) / max(1, len(e["raws"] | s["raws"])), sk) for sk, s in theirs.items()]
        best[k] = max(scored, default=(0.0, None))
    matched = {sk for score, sk in best.values() if score >= 0.2}
    report += [f"## {day}", "",
               f"- 当天主私聊 {len(window_raws)} 条；旧系统有效 Event {len(theirs)} 条（另 {replaced} 条后来被新版替代，不比），"
               f"引用 {len(cited_s & window_raws)} 条消息；"
               f"新的写了 {len(mine)} 条（引用 {len(cited_n & window_raws)} 条），两边都引用的 {len(cited_s & cited_n & window_raws)} 条",
               f"- 新的 Event 里和旧系统某条对得上的（引用重合 ≥20%）：{sum(1 for s, _ in best.values() if s >= 0.2)}/{len(mine)}；"
               f"旧系统的被对上的：{len(matched)}/{len(theirs)}", ""]
    for k, e in mine.items():
        score, sk = best[k]
        report += [f"### 新：{e['title']}（{len(e['body'])} 字，引用 {len(e['raws'])} 条）",
                   f"对应旧系统：{theirs[sk]['title'] if sk and score >= 0.2 else '无'}" + (f"（重合 {score:.0%}）" if sk and score >= 0.2 else ""),
                   "", e["body"], ""]
    left = [s for k, s in theirs.items() if k not in matched]
    if left:
        report += ["### 旧系统有、新的没对上的", ""] + [f"- {s['title']}（{len(s['body'])} 字，引用 {len(s['raws'])} 条）" for s in left] + [""]
    return {"legacy": len(theirs), "new": len(mine), "matched_new": sum(1 for s, _ in best.values() if s >= 0.2),
            "matched_legacy": len(matched)}


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("days", nargs="+")
    p.add_argument("--run", action="store_true")
    p.add_argument("--max-calls", type=int, default=15)
    p.add_argument("--model", default="", help="--run 时用模型清单里的哪个模型")
    args = p.parse_args()
    who = names()
    tmp = Path(tempfile.mkdtemp())
    copy = tmp / "copy.sqlite3"
    shutil.copy(SNAP, copy)
    try:
        store.init(copy)
        usage.init(copy)
        hidden = {}
        with store.transaction(copy) as conn:            # 藏起旧系统这几天的 Event，免得被当成"可以续接的"
            for day in args.days:
                hidden[day] = legacy_events(conn, *window(day))
                for k in hidden[day]:
                    conn.execute("UPDATE memories SET status='superseded' WHERE id=?", (k,))
        total, report = {}, [f"# 整理 Event 对比（{datetime.now():%Y-%m-%d %H:%M}，新：{'真调模型' if args.run else '只估算'}）", ""]
        llm = CachedLLM(GatewayLLM(copy, pick_model(args.model))) if args.run else None
        calls = 0
        for day in sorted(args.days):
            start, end = window(day)
            with store.reading(copy) as conn:
                msgs = org.load(conn, [MAIN], start, end)
                segs = [s for s in org.segments(msgs) if s.messages[-1].ts <= end]
                est = estimate(conn, segs, who)
            print(day, "估算：", est, flush=True)
            if not args.run:
                continue
            if calls + est["calls"] > args.max_calls:
                print(f"{day} 要 {est['calls']} 次，超过 --max-calls {args.max_calls}，停", flush=True)
                break
            got = await org.run(copy, llm, [MAIN], since=start, until=end, now=end + 86400, names=who, limit=args.max_calls)
            calls += est["calls"]
            with store.reading(copy) as conn:
                stat = compare(day, hidden[day], {k: v for k, v in ours(conn).items()
                                                  if v["raws"] & {m.id for m in msgs}}, {m.id for m in msgs}, report)
                seg_rows = conn.execute("SELECT status, count(*) FROM organize_segments GROUP BY 1").fetchall()
            total[day] = {**{k: v for k, v in got.items() if k != "events"}, **stat}
            print(day, "结果：", total[day], "段状态", dict(seg_rows), flush=True)
        if args.run:
            with sqlite3.connect(copy) as conn:
                u = conn.execute("SELECT count(*), sum(input_tokens), sum(cache_read_tokens), sum(cache_write_tokens), "
                                 "sum(output_tokens) FROM model_calls WHERE purpose='memory_organize'").fetchone()
            line = (f"模型调用 {u[0]} 次（另 {llm.hits} 次用了缓存的回复）：输入 {u[1]}、缓存读 {u[2]}、缓存写 {u[3]}、"
                    f"输出 {u[4]} tokens")
            print(line)
            report += ["## 花费", "", f"- {line}", f"- 对照：旧系统记忆后台 10-29~11-01 每天输入 160 万~460 万 tokens（含 Event、防撤退等）"]
            out = PRIVATE / f"organize_report_{'_'.join(sorted(args.days))}.md"
            out.write_text("\n".join(report) + "\n")
            os.chmod(out, 0o600)
            print("报告：", out)
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    asyncio.run(main())
