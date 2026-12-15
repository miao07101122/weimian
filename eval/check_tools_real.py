"""用真实导入的库试一遍工具（不联网、不花钱）：查询向量从评测缓存里取，没有重排。

  sudo env PYTHONPATH=. .venv/bin/python eval/check_tools_real.py
只打印编号、条数、分数、耗时，不打印记忆内容。在库的临时副本上跑，不改原库。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from array import array
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from weimian_memory import store, vectors  # noqa: E402
from weimian_memory.tools import MemoryTools  # noqa: E402
from weimian_memory.vectors import QUERY_INSTRUCTION  # noqa: E402

DB = HERE.parent / "data_private" / "weimian-memory.sqlite3"
CACHE = HERE / "cache_private" / "cache.sqlite3"
RUN = HERE / "cache_private" / "last_run.json"


class CachedEmbedder:
    model = "Qwen/Qwen3-Embedding-8B"

    def __init__(self):
        self.cache = sqlite3.connect(f"file:{CACHE}?mode=ro", uri=True)

    async def embed(self, texts, *, query):
        out = []
        for t in texts:
            prepared = f"Instruct: {QUERY_INSTRUCTION}\nQuery: {t}" if query else t[:6000]
            key = hashlib.sha256(f"{self.model}\0{prepared}".encode()).hexdigest()
            row = self.cache.execute("SELECT v FROM vec WHERE k=?", (key,)).fetchone()
            if row is None:
                raise vectors.EmbeddingError("缓存里没有")
            v = array("f")
            v.frombytes(row[0])
            out.append(v)
        return out


def pct(values, ps=(5, 25, 50, 75, 95)):
    values = sorted(values)
    return {p: round(values[min(len(values) - 1, int(len(values) * p / 100))], 3) for p in ps}


async def main():
    tmp = Path(tempfile.mkdtemp())
    copy = tmp / "copy.sqlite3"
    shutil.copy(DB, copy)
    store.init(copy)          # 旧库补上后来加的表（memory_images），只在临时副本上
    tools = MemoryTools(copy, CachedEmbedder(), None, fill_on_write=False)
    cases = json.loads(RUN.read_text())
    top5 = top20 = n = 0
    times = []
    for q, v in cases.items():
        if not v["gold"]:
            continue
        gold = {g for g in v["gold"]}
        started = time.monotonic()
        result = await tools.call("search", {"query": q, "max_results": 20})
        times.append(time.monotonic() - started)
        got = [i["id"] for i in result["items"]]
        rank = min((got.index(g) + 1 for g in gold if g in got), default=None)
        n += 1
        top5 += rank is not None and rank <= 5
        top20 += rank is not None
    print(f"主动搜索（向量+cue+关键词，RRF，无重排）：答案在前5 {top5}/{n}，前20 {top20}/{n}；"
          f"每次 {statistics.median(times):.2f}s（中位）/ {max(times):.2f}s（最慢），纯 Python 算余弦")

    conn = sqlite3.connect(copy)
    pairs = conn.execute("SELECT s.id, s.source_event_id FROM memories s WHERE s.source_event_id IS NOT NULL").fetchall()
    scenes = [r[0] for r in conn.execute("SELECT id FROM memories WHERE kind='scene' AND status='active'")]

    def vec(memory_id):
        row = conn.execute("SELECT vector FROM vectors WHERE memory_id=? AND part=0", (memory_id,)).fetchone()
        return vectors.from_blob(row[0]) if row else None

    def cos(a, b):
        return sum(x * y for x, y in zip(a, b))
    same = [cos(a, b) for s, e in pairs if (a := vec(s)) is not None and (b := vec(e)) is not None]
    random.seed(1)
    rand = [cos(vec(a), vec(b)) for a, b in (random.sample(scenes, 2) for _ in range(1500))
            if vec(a) is not None and vec(b) is not None]
    print(f"Event 和由它写成的 Scene（{len(same)} 对）：{pct(same)}")
    print(f"随便两条 Scene（{len(rand)} 对）：{pct(rand)}")
    for t in (0.65, 0.70, 0.75, 0.80, 0.85):
        print(f"  门槛 {t}: 同一件事能抓到 {sum(s >= t for s in same)}/{len(same)}，随便两条误报 "
              f"{sum(s >= t for s in rand)}/{len(rand)}")

    box = await tools.call("list_event_mailbox", {})
    print("沉淀信箱：能处理", len(box["items"]), "counts", box["counts"])
    for item in box["items"]:
        detail = await tools.call("read_event_mailbox", {"event_id": item["candidate_id"]})
        print(f"  {item['candidate_id'][:14]}… 证据 {item['evidence_count']} 条，前后10分钟聊天 "
              f"{len(detail['chat']['messages'])} 条（还有下一页：{detail['chat']['has_more']}），"
              f"相似的旧记忆 {len(detail.get('similar_scenes', []))} 条")
    stats = await tools.call("memory_stats", {})
    print("统计：", {k: v for k, v in stats.items() if k != "views"})
    page = await tools.call("search", {"query": "", "date_from": "2026-10-01", "max_results": 5})
    print("按日期翻 10 月起：第一页", len(page["items"]), "条，还有更多", page["has_more"])
    shutil.rmtree(tmp)


if __name__ == "__main__":
    asyncio.run(main())
