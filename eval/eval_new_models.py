"""换向量/重排模型（11-12 向量服务商欠费换另一家服务商）：在库副本上用新模型重算全部向量、重算例句，跑 47 题，扫门槛。

  sudo bash -c 'set -a; . <deploy-dir> . <deploy-dir> set +a;
                PYTHONPATH=. .venv/bin/python eval/eval_new_models.py 库备份.sqlite3 工作副本.sqlite3 例句原文.json 例句输出.json'

- 工作副本没有就从备份拷，向量全部清掉重算（算完的副本可以直接搬上线）；已经算完就不重算。
- 重排分数按（模型, 问题, 文字）存 eval/cache_private/new_scores.json，重跑不再花钱。
- 只打印问题前 14 字、编号、分数。
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import eval_common as ec  # noqa: E402
from eval_recall import RUN, report  # noqa: E402
from weimian_memory import store, vectors  # noqa: E402
from weimian_memory.config import model_services  # noqa: E402
from weimian_memory.images import fill_pending as fill_images  # noqa: E402
from weimian_memory.recall import Policy, recall  # noqa: E402
from weimian_memory.routes import Routes, build  # noqa: E402

SCORES = HERE / "cache_private" / "new_scores.json"


class CachedReranker:
    def __init__(self, inner):
        self.inner, self.model = inner, inner.model
        self.cache = json.loads(SCORES.read_text()) if SCORES.exists() else {}
        self.calls = 0

    async def score(self, query, documents):
        keys = [ec.key(self.model, query, d) for d in documents]
        todo = [i for i, k in enumerate(keys) if k not in self.cache]
        if todo:
            got = await self.inner.score(query, [documents[i] for i in todo])
            self.calls += len(todo)
            for i, s in zip(todo, got):
                self.cache[keys[i]] = s
            SCORES.write_text(json.dumps(self.cache))
        return [self.cache[k] for k in keys]


class CachedEmbedder:
    def __init__(self, inner):
        self.inner, self.model, self.cache = inner, inner.model, {}

    async def embed(self, texts, *, query):
        todo = [t for t in texts if (t, query) not in self.cache]
        if todo:
            for t, v in zip(todo, await self.inner.embed(todo, query=query)):
                self.cache[(t, query)] = v
        return [self.cache[(t, query)] for t in texts]


async def reembed(backup: Path, work: Path, embedder) -> None:
    if not work.exists():
        shutil.copy(backup, work)
        os.chmod(work, 0o600)
        store.init(work)
        with store.transaction(work) as conn:
            conn.execute("DELETE FROM vectors")
            conn.execute("DELETE FROM vector_state")
            conn.execute("DELETE FROM vector_pending")
            conn.execute("INSERT INTO vector_pending (memory_id, queued_at) SELECT id, ? FROM memories", (store.now(),))
            conn.execute("UPDATE memory_images SET vector=NULL, vector_error=''")
            vectors.bump(conn)
    started = time.monotonic()
    while True:
        out = await vectors.fill_pending(work, embedder, limit=100)
        print(f"  向量：还剩 {out.get('remaining')}（{time.monotonic() - started:.0f}s）", flush=True)
        if out["status"] == "ok":
            break
        if not out.get("done"):
            raise SystemExit(f"向量算不动了：{out}")
    print("  图片：", await fill_images(work, embedder))


async def main():
    backup, work, examples, routes_out = map(Path, sys.argv[1:5])
    raw_embedder, raw_reranker = model_services()
    print("向量模型", raw_embedder.model, raw_embedder.dimensions, "重排", raw_reranker.model)
    await reembed(backup, work, raw_embedder)
    names = {"ai_name": os.environ.get("WEIMIAN_AI_NAME", ""), "user_name": os.environ.get("WEIMIAN_USER_NAME", "")}
    if not routes_out.exists():
        routes_out.write_text(json.dumps(await build(examples, raw_embedder, names)))
        os.chmod(routes_out, 0o600)
    routes = Routes.load(routes_out)
    embedder, reranker = CachedEmbedder(raw_embedder), CachedReranker(raw_reranker)
    cases = json.loads(RUN.read_text())

    # 例句判断：和线上记录的 recall/skip 对一遍，并打印分数分布方便调门槛
    print("\n例句判断（新模型）和线上记录：")
    same = 0
    for q, v in cases.items():
        d = routes.decide((await embedder.embed([q], query=True))[0])
        ok = d["action"] == v["baseline"].get("route")
        same += ok
        kind = "闲聊" if v["gold"] is None else "带答案"
        print(f"  {'  ' if ok else '✗ '}{kind} {q[:14]:<14} 新={d['action']}/{d.get('route')}/{d.get('score', 0):.3f}"
              f"/{d.get('reason')} 旧={v['baseline'].get('route')}")
    print(f"一样 {same}/{len(cases)}")

    thresholds = [float(t) for t in os.environ.get("THRESHOLDS", "0.80,0.75,0.70,0.65,0.60,0.55,0.50").split(",")]
    floor = os.environ.get("FLOOR")
    policies = {}
    for t in thresholds:
        p = Policy(floor_all=False, threshold=t)
        if floor:
            p = dataclasses.replace(p, floor=float(floor))
        policies[f"门槛 {t}"] = (p, True)
    if os.environ.get("NO_ROUTES"):
        policies.update({f"没例句 floor_all 门槛 {t}": (Policy(threshold=t), False) for t in thresholds[:3]})
    index = vectors.Index(work)
    results = {}
    for name, (policy, use_routes) in policies.items():
        per = {}
        for q in cases:
            started = time.monotonic()
            out = await recall(work, index, embedder, reranker, q, set(), policy, routes if use_routes else None, names)
            per[q] = (out, time.monotonic() - started)
        results[name] = per
    report(cases, results)

    # 答案的分数 vs 闲聊里最高的分数（看门槛放哪）
    pos = {q: set(v["gold"]) for q, v in cases.items() if v["gold"]}
    neg = [q for q, v in cases.items() if v["gold"] is None]
    per = results[next(iter(results))]
    gold_scores, neg_scores, gold_vec = [], [], []
    for q, g in pos.items():
        pool = {p["id"]: p for p in per[q][0].detail.get("pool", [])}
        got = [pool[x.split(":", 1)[1]] for x in g if x.split(":", 1)[1] in pool]
        if got:
            gold_scores.append(max(p.get("rerank", 0) for p in got))
            gold_vec.append(max(p.get("vector", 0) for p in got))
    for q in neg:
        pool = per[q][0].detail.get("pool", [])
        if pool:
            neg_scores.append(max(p.get("rerank", 0) for p in pool))
    print("\n答案重排分（每题最高）：", sorted(round(s, 2) for s in gold_scores))
    print("答案向量分：", sorted(round(s, 2) for s in gold_vec))
    print("闲聊候选里最高重排分：", sorted(round(s, 2) for s in neg_scores))
    print(f"重排新调用 {reranker.calls} 条")


if __name__ == "__main__":
    asyncio.run(main())
