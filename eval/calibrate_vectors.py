"""换向量模型后，向量门槛新旧对照：同一对（记忆-记忆、问题-记忆）新旧模型各算一个余弦，旧门槛附近的对子在新模型下是多少分。

  sudo env PYTHONPATH=. .venv/bin/python eval/calibrate_vectors.py 旧库.sqlite3 新向量库.sqlite3

- 记忆-记忆：每条整篇向量取旧模型下最像的 15 条 + 随机 15 条（写入查重、整理找相似、查重复用）。
- 问题-记忆：47 题的旧问题向量在评测缓存里，新问题向量现算（召回 floor、cue、主动搜索下限用）。
- 只打印分数。
"""
from __future__ import annotations

import asyncio
import json
import random
import sqlite3
import statistics
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from check_tools_real import RUN, CachedEmbedder  # noqa: E402
from weimian_memory.config import model_services  # noqa: E402


def load(path, parts):
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    out = {}
    for mid, part, blob in conn.execute("SELECT memory_id, part, vector FROM vectors"):
        if parts(part):
            out.setdefault(mid, []).append(np.frombuffer(blob, dtype=np.float32))
    return out


def table(pairs, thresholds, label):
    old = np.array([p[0] for p in pairs])
    new = np.array([p[1] for p in pairs])
    print(f"\n【{label}】{len(pairs)} 对，相关系数 {np.corrcoef(old, new)[0, 1]:.3f}")
    # 分位对齐：旧分数在全部对子里排第几，新分数取同一名次
    for t in thresholds:
        near = new[np.abs(old - t) <= 0.015]
        q = (old < t).mean()
        mapped = float(np.quantile(new, q))
        med = f"{statistics.median(near):.3f}（{len(near)} 对）" if len(near) else "无"
        print(f"  旧 {t:.2f} → 新：同名次 {mapped:.3f}；旧分在 ±0.015 内的对子新分中位 {med}")


def best(vs_a, vs_b):
    return max(float(a @ b) for a in vs_a for b in vs_b)


async def main():
    old_db, new_db = sys.argv[1:3]
    random.seed(7)
    # 记忆-记忆（整篇 part=0）
    old0, new0 = load(old_db, lambda p: p == 0), load(new_db, lambda p: p == 0)
    ids = sorted(set(old0) & set(new0))
    om = np.stack([old0[i][0] for i in ids])
    nm = np.stack([new0[i][0] for i in ids])
    so = om @ om.T
    pairs = set()
    for i in range(len(ids)):
        order = np.argsort(-so[i])[1:16]
        pairs.update((min(i, j), max(i, j)) for j in order)
        pairs.update((min(i, j), max(i, j)) for j in random.sample(range(len(ids)), 15) if j != i)
    mm = [(float(so[i, j]), float(nm[i] @ nm[j])) for i, j in pairs]
    table(mm, [0.60, 0.75, 0.85, 0.90], "记忆-记忆（整篇）")

    # 问题-记忆：整篇+分段取最高，cue 单独
    cases = json.loads(RUN.read_text())
    old_q, new_q = CachedEmbedder(), model_services()[0]
    qs = list(cases)
    ov = await old_q.embed(qs, query=True)
    nv = await new_q.embed(qs, query=True)
    for label, parts, ts in (("问题-记忆 整篇/分段", lambda p: p >= 0, [0.40, 0.45, 0.50]),
                             ("问题-cue", lambda p: p < 0, [0.50, 0.55, 0.60])):
        olds, news = load(old_db, parts), load(new_db, parts)
        common = sorted(set(olds) & set(news))
        qd = []
        for o, n in zip(ov, nv):
            o = np.frombuffer(np.array(o, dtype=np.float32).tobytes(), dtype=np.float32)
            n = np.array(n, dtype=np.float32)
            so_ = {m: max(float(v @ o) for v in olds[m]) for m in common}
            top = sorted(common, key=lambda m: -so_[m])[:40] + random.sample(common, 40)
            qd += [(so_[m], max(float(v @ n) for v in news[m])) for m in set(top)]
        table(qd, ts, label)


if __name__ == "__main__":
    asyncio.run(main())
