"""第 3 步评测：新系统的自动召回（weimian_memory/recall.py）在真实导入库上跑 47 题，和旧系统线上结果（基线）比。

  sudo env PYTHONPATH=. .venv/bin/python eval/eval_recall.py [--offline] [--threshold-ab]

- 问题向量用评测缓存（check_tools_real.CachedEmbedder，不花钱）；重排先查缓存（eval_common），没有才调
  WEIMIAN_RERANK_* 配置的重排服务（和线上同一个 HttpReranker，不绑定服务商；--offline 时报错退出）。
- 基线用 cache_private/last_run.json 里的 baseline（11-01 索引恢复后重测的）。
- 两种一起比：所有候选都要过向量门槛（floor_all，默认）、前 6 名不设门槛。
- 名字（重排换"你的/我的"用）从 WEIMIAN_AI_NAME / WEIMIAN_USER_NAME 读。
- 只打印问题前 14 字、编号、分数；在库的临时副本上跑。
"""
from __future__ import annotations

import asyncio
import json
import shutil
import statistics
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import eval_common as ec  # noqa: E402
from check_tools_real import DB, RUN, CachedEmbedder  # noqa: E402
from weimian_memory import store, vectors  # noqa: E402
from weimian_memory.recall import Policy, recall  # noqa: E402



OFFLINE = "--offline" in sys.argv
USED = Counter()


class CachedReranker:
    """线上同款重排（HttpReranker，同样的文字和指令）；分数按（模型, 问题, 文字）缓存。"""

    def __init__(self):
        self.inner = ec.reranker(OFFLINE)
        self.model = ec.rerank_model_name(self.inner)

    async def score(self, query, documents):
        keys = [ec.key(self.model, query, d) for d in documents]
        out = [ec.score_get(k) for k in keys]
        todo = [i for i, v in enumerate(out) if v is None]
        USED["rerank_docs"] += len(documents)
        USED["rerank_cached"] += len(documents) - len(todo)
        if todo and self.inner is None:
            raise RuntimeError(f"--offline：有 {len(todo)} 条重排分数不在缓存里")
        if todo:
            got = await self.inner.score(query, [documents[i] for i in todo])
            for i, v in zip(todo, got):
                out[i] = v
                ec.score_put(keys[i], v)
            ec.cache_db().commit()
        return out


POLICIES = {"floor_all（默认）": Policy(), "前 6 名不设门槛": Policy(floor_all=False)}
if "--threshold-ab" in sys.argv:     # 重排门槛对比（换了重排指令后要重跑校准）
    POLICIES = {f"门槛 {t}": Policy(threshold=t) for t in (0.75, 0.70, 0.65, 0.60)}


async def main():
    tmp = Path(tempfile.mkdtemp())
    copy = tmp / "copy.sqlite3"
    shutil.copy(DB, copy)
    store.init(copy)          # 旧库补上后来加的表（memory_images），只在临时副本上
    try:
        cases = json.loads(RUN.read_text())
        embedder, reranker, index = CachedEmbedder(), CachedReranker(), vectors.Index(copy)
        names = ec.names()
        results = {}
        for name, policy in POLICIES.items():
            per = {}
            for q in cases:
                started = time.monotonic()
                out = await recall(copy, index, embedder, reranker, q, set(), policy, names)
                per[q] = (out, time.monotonic() - started)
            results[name] = per
        report(cases, results)
    finally:
        shutil.rmtree(tmp)
    print(f"重排：{USED['rerank_docs']} 条（缓存 {USED['rerank_cached']}）")


def report(cases, results):
    pos = {q: set(v["gold"]) for q, v in cases.items() if v["gold"]}
    neg = [q for q, v in cases.items() if v["gold"] is None]
    nogold = [q for q, v in cases.items() if v["gold"] == []]
    base = {q: v["baseline"]["selected"] for q, v in cases.items()}
    hit = sum(bool(set(base[q]) & g) for q, g in pos.items())
    false = sum(bool(ec.wrong(q, base[q])) for q in neg)
    print(f"带答案 {len(pos)} 题、闲聊 {len(neg)} 题（另 {len(nogold)} 题库里没答案，不计）")
    print(f"旧系统线上（11-01 恢复索引后）：命中 {hit}/{len(pos)}，闲聊误召回 {false}/{len(neg)}")
    for name, per in results.items():
        hits = sum(bool(set(per[q][0].selected) & g) for q, g in pos.items())
        inpool = sum(any(x.split(":", 1)[1] in {p["id"] for p in per[q][0].detail.get("pool", [])} for x in g)
                     for q, g in pos.items())
        wrong = sum(bool(ec.wrong(q, per[q][0].selected)) for q in neg)
        sizes = [len(per[q][0].detail.get("pool", [])) for q in per]
        neg_sizes = [len(per[q][0].detail.get("pool", [])) for q in neg]
        ms = [per[q][1] for q in per]
        status = Counter(per[q][0].status for q in per)
        ctx = [len(per[q][0].context) for q in per if per[q][0].context]
        print(f"\n【{name}】命中 {hits}/{len(pos)}，答案进候选 {inpool}/{len(pos)}，闲聊误召回 {wrong}/{len(neg)}")
        print(f"  候选平均 {statistics.mean(sizes):.1f} 条（闲聊 {statistics.mean(neg_sizes):.1f}，"
              f"闲聊里送重排的 {sum(1 for s in neg_sizes if s)}/{len(neg)} 题）；状态 {dict(status)}")
        print(f"  每次 {statistics.median(ms):.2f}s（中位）/ {max(ms):.2f}s（最慢，纯 Python 算余弦）；"
              f"带了记忆的 {len(ctx)} 题，注入文字平均 {statistics.mean(ctx) if ctx else 0:.0f} 字、最长 {max(ctx, default=0)} 字")
        both = sum(bool(set(per[q][0].selected) & g) and bool(set(base[q]) & g) for q, g in pos.items())
        only_new = [q for q, g in pos.items() if set(per[q][0].selected) & g and not set(base[q]) & g]
        only_old = [q for q, g in pos.items() if set(base[q]) & g and not set(per[q][0].selected) & g]
        print(f"  和旧系统比：都中 {both}，只有新的中 {len(only_new)}，只有旧系统中 {len(only_old)}")
        for q, g in pos.items():
            o = per[q][0]
            if set(o.selected) & g:
                continue
            ids = {p["id"]: p for p in o.detail.get("pool", [])}
            got = [ids[x.split(":", 1)[1]] for x in g if x.split(":", 1)[1] in ids]
            why = (f"进了候选、重排最高 {max(p.get('rerank', 0) for p in got):.2f}" if got else "没进候选")
            mark = "" if q in only_old else ""
            print(f"    没中：{q[:14]:<14} {why}；选了 {o.selected or '无'}{mark}")
        for q in neg:
            if ec.wrong(q, per[q][0].selected):
                print(f"    误召回：{q[:14]} → {per[q][0].selected}")


if __name__ == "__main__":
    asyncio.run(main())
