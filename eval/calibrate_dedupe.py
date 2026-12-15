"""查重门槛校准：把已有的 113 条"由 Event 写成的 Scene"当成新写入，看每次会冒出几条候选。

  sudo env PYTHONPATH=. .venv/bin/python eval/calibrate_dedupe.py
不联网。打印候选条数分布，和几对不同分数段的标题（用来人工判断是不是真重复），不打印正文。
"""
from __future__ import annotations

import sqlite3
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from weimian_memory import vectors, writes  # noqa: E402

DB = HERE.parent / "data_private" / "weimian-memory.sqlite3"


def main():
    index = vectors.Index(DB)
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    title = dict(conn.execute("SELECT id, title FROM memories"))
    date = dict(conn.execute("SELECT id, date FROM memories"))
    active = {r[0] for r in conn.execute("SELECT id FROM memories WHERE kind='scene' AND status='active'")}
    samples = [r[0] for r in conn.execute("SELECT id FROM memories WHERE source_event_id IS NOT NULL AND status='active'")]
    topic_counts = {t: Counter() for t in (0.75, 0.80, 0.85, 0.90)}
    time_counts = {t: Counter() for t in (0.65, 0.70, 0.75)}
    examples = []
    for s in samples:
        v = index.vector_of(s)
        if v is None:
            continue
        body, _ = index.best(v)
        others = {m: sc for m, (sc, _) in body.items() if m in active and m != s}
        for t in topic_counts:
            topic_counts[t][min(3, sum(sc >= t for sc in others.values()))] += 1
        for t in time_counts:
            time_counts[t][min(3, sum(sc >= t and writes.near(date[s], date[m]) for m, sc in others.items()))] += 1
        examples += [(sc, s, m) for m, sc in others.items() if sc >= 0.75]
    n = len(samples)
    print(f"把 {n} 条当新写入：")
    for t, c in topic_counts.items():
        print(f"  只看内容像（≥{t}）：0 条候选 {c[0]}，1 条 {c[1]}，2 条 {c[2]}，3+ {c[3]}")
    for t, c in time_counts.items():
        print(f"  同一天前后 + 像（≥{t}）：0 条候选 {c[0]}，1 条 {c[1]}，2 条 {c[2]}，3+ {c[3]}")
    examples.sort(reverse=True)
    seen, shown = set(), 0
    for band in ((0.95, 1.01), (0.90, 0.95), (0.85, 0.90), (0.80, 0.85), (0.75, 0.80)):
        picks = [e for e in examples if band[0] <= e[0] < band[1] and frozenset(e[1:]) not in seen][:3]
        for sc, s, m in picks:
            seen.add(frozenset((s, m)))
            print(f"  {sc:.3f}  「{title[s][:24]}」({date[s]}) ↔ 「{title[m][:24]}」({date[m]})")
            shown += 1


if __name__ == "__main__":
    main()
