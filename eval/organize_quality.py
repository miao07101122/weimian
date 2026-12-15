"""整理结果体检（只读、不调模型、不花钱）：改整理规则前后各跑一次，比数字。

  python eval/organize_quality.py --db 库的副本.sqlite3 [--from 2026-11-10] [--to 2026-11-21] [--json]

只看自动整理写的 Event（origin=organize），按记忆日期筛。每条算：
- 证据散不散：绑的原话按会话里的先后排，断成几块（skipped_between = 块和块之间断开几次）。断成好几块（东一块西一块）
  多半是把几件事拼成了一条；整块连着的是一件事。
- 跨了几段：证据跨了几个 30 分钟停顿切出来的段（续接会跨段，正常；新建的跨段可疑）。
- 正文长度分布、半成品格式漏进正文（```、{"action"、<tool_call>、[编号] 这类）、噪声（工具日志、JSON）。
- 「」引号里的话在证据原话里找不到的（被程序去引号前的漏网）、正文里证据原话没有的数字。
- 同一天标题相似的对数（两字词重合 ≥ 0.6）：可能是一件事写了两条。
- 整理时没收的（organize_drops）按原因计数。
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import statistics
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from weimian_memory.organize import GAP, LOOSE, NUMBER, QUOTE  # noqa: E402
from weimian_memory.text import tokens  # noqa: E402

LEAK = re.compile(r"```|\{\s*\"(?:action|events|thought)\"|<tool_call>|</?inner_voice>|\[\d{1,3}\]")
NOISE = re.compile(r"HTTP \d{3}|Traceback|stderr|\"tool\"\s*:|exit code", re.I)
SAME_TITLE = 0.6


def _loose(text: str) -> str:
    return LOOSE.sub("", text).casefold()


def _similar(a: str, b: str) -> float:
    x, y = set(tokens(a)), set(tokens(b))
    return len(x & y) / min(len(x), len(y)) if x and y else 0.0


def check(conn: sqlite3.Connection, date_from: str = "", date_to: str = "￿") -> dict:
    conn.row_factory = sqlite3.Row
    events = conn.execute("SELECT id, title, body, date FROM memories WHERE kind='event' AND origin='organize' "
                          "AND status IN ('active','outdated') AND date>=? AND date<=? ORDER BY date, id",
                          (date_from, date_to)).fetchall()
    per, lengths, blocks, gaps_skipped, segs = [], [], [], [], []
    counts = Counter()
    by_day: dict[str, list] = {}
    for e in events:
        ev = conn.execute("SELECT raw_id, session, ts, text FROM evidence WHERE memory_id=? AND active=1 "
                          "AND raw_id IS NOT NULL ORDER BY ts, raw_id", (e["id"],)).fetchall()
        lengths.append(len(e["body"]))
        by_day.setdefault(e["date"], []).append(e)
        item = {"id": e["id"], "title": e["title"], "date": e["date"], "evidence": len(ev)}
        if not ev:
            counts["没有证据"] += 1
            per.append(item)
            continue
        # 证据在会话里的位置：同一会话、首尾之间的所有（没被替换的）原话
        mine = {r["raw_id"] for r in ev}
        n_blocks, skipped, n_segs = 0, 0, 0
        for session in dict.fromkeys(r["session"] for r in ev):
            ts = [r["ts"] for r in ev if r["session"] == session]
            rows = conn.execute("SELECT id, ts FROM raw_messages WHERE session=? AND ts BETWEEN ? AND ? "
                                "AND coalesce(json_extract(extra,'$.superseded'),0)!=1 ORDER BY ts, id",
                                (session, min(ts), max(ts))).fetchall()
            inside, last_ts = False, None
            for r in rows:
                if last_ts is not None and r["ts"] - last_ts >= GAP:
                    n_segs += 1
                last_ts = r["ts"]
                if r["id"] in mine:
                    if not inside:
                        n_blocks += 1
                    inside = True
                else:
                    if inside:
                        skipped += 1
                    inside = False
            n_segs += 1
        blocks.append(n_blocks)
        gaps_skipped.append(skipped)
        segs.append(n_segs)
        said = _loose("\n".join(r["text"] for r in ev))
        quotes = [m[1] if m[1] is not None else m[2] for m in QUOTE.finditer(e["body"])]   # 12-02：QUOTE 也认“”，有两个分组
        odd_quotes = [q for q in quotes if _loose(q) and _loose(q) not in said]
        source = "\n".join(r["text"] for r in ev)
        odd_numbers = [x for x in dict.fromkeys(NUMBER.findall(e["body"])) if len(x) >= 2 and x not in source]
        leak, noise = bool(LEAK.search(e["body"])), bool(NOISE.search(e["body"]))
        counts["证据断成 3 块以上"] += n_blocks >= 3
        counts["跨了 2 段以上"] += n_segs >= 2
        counts["引号对不上原话"] += bool(odd_quotes)
        counts["有原话没有的数字"] += bool(odd_numbers)
        counts["半成品格式漏进正文"] += leak
        counts["像工具日志"] += noise
        item.update(blocks=n_blocks, skipped=skipped, segments=n_segs, chars=len(e["body"]))
        if odd_quotes:
            item["odd_quotes"] = [q[:30] for q in odd_quotes[:3]]
        if odd_numbers:
            item["odd_numbers"] = odd_numbers[:5]
        if leak:
            item["leak"] = True
        per.append(item)
    similar = []
    for day, rows in by_day.items():
        for i, a in enumerate(rows):
            for b in rows[i + 1:]:
                s = _similar(a["title"], b["title"])
                if s >= SAME_TITLE:
                    similar.append({"date": day, "a": a["title"], "b": b["title"], "overlap": round(s, 2)})
    drops = {}
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='organize_drops'").fetchone():
        drops = dict(conn.execute("SELECT reason, count(*) FROM organize_drops GROUP BY reason").fetchall())

    def dist(values):
        if not values:
            return {}
        q = statistics.quantiles(values, n=4) if len(values) > 1 else [values[0]] * 3
        return {"min": min(values), "p25": round(q[0]), "median": round(q[1]), "p75": round(q[2]), "max": max(values)}

    n = len(events)
    return {"events": n, "range": [date_from or "最早", date_to if date_to != "￿" else "最新"],
            "ratios": {k: f"{v}/{n} ({v / n:.0%})" for k, v in counts.items()} if n else {},
            "chars": dist(lengths), "blocks": dist(blocks), "skipped_between": dist(gaps_skipped),
            "same_day_similar_titles": len(similar), "similar": similar[:20], "dropped": drops,
            "worst": sorted((p for p in per if p.get("blocks")), key=lambda p: (-p["blocks"], -p["skipped"]))[:10]}


def main(argv=None):
    parser = argparse.ArgumentParser(description="整理结果体检（只读，不调模型）")
    parser.add_argument("--db", type=Path, required=True, help="库的路径（建议用副本）")
    parser.add_argument("--from", dest="date_from", default="")
    parser.add_argument("--to", dest="date_to", default="￿")
    parser.add_argument("--json", action="store_true", help="整份 JSON（含标题）；默认只打数字")
    args = parser.parse_args(argv)
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    out = check(conn, args.date_from, args.date_to)
    if not args.json:                       # 默认不打标题（标题是记忆内容）
        out = {k: v for k, v in out.items() if k not in ("similar", "worst")}
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
