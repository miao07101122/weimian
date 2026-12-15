"""字面通道（Policy.literal）开之前/开之后，47 题对照。调真的另一家服务商向量和重排（花钱，先问她）。

  sudo bash -c 'set -a; . <deploy-dir> set +a;
                PYTHONPATH=. .venv/bin/python eval/eval_literal.py 库副本.sqlite3 题目.json routes.json [--max-calls 300]'

- 库副本要先建好原话索引（python -m weimian_memory.rawindex --db 副本 --memories）。只读用，不写线上。
- 向量按问题缓存（两轮共用，一题一次）；重排按（问题, 文档）缓存，开之后那轮只给新进候选的文档调。
- 调用次数到 --max-calls 就停（抛错），打印每轮命中、误召回和总调用次数。只打印问题前 14 字。
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from weimian_memory import vectors  # noqa: E402
from weimian_memory.config import model_services  # noqa: E402
from weimian_memory.recall import Policy, recall  # noqa: E402
from weimian_memory.turns import load_routes  # noqa: E402


class Budget:
    def __init__(self, limit: int):
        self.limit, self.embed, self.rerank = limit, 0, 0

    def take(self, kind: str) -> None:
        if self.embed + self.rerank >= self.limit:
            raise SystemExit(f"调用次数到上限 {self.limit} 了，停")
        setattr(self, kind, getattr(self, kind) + 1)


class Embedder:
    def __init__(self, inner, budget):
        self.inner, self.model, self.budget, self.cache = inner, inner.model, budget, {}

    async def embed(self, texts, *, query):
        todo = [t for t in dict.fromkeys(texts) if (t, query) not in self.cache]
        for start in range(0, len(todo), 10):
            chunk = todo[start:start + 10]
            self.budget.take("embed")
            for t, v in zip(chunk, await self.inner.embed(chunk, query=query)):
                self.cache[(t, query)] = v
        return [self.cache[(t, query)] for t in texts]


class Reranker:
    def __init__(self, inner, budget):
        self.inner, self.model, self.budget, self.cache = inner, inner.model, budget, {}

    async def score(self, query, documents):
        todo = [d for d in dict.fromkeys(documents) if (query, d) not in self.cache]
        for start in range(0, len(todo), 20):     # HttpReranker 一次最多 20 条
            chunk = todo[start:start + 20]
            self.budget.take("rerank")
            for d, s in zip(chunk, await self.inner.score(query, chunk)):
                self.cache[(query, d)] = s
        return [self.cache[(query, d)] for d in documents]


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("db", type=Path)
    ap.add_argument("cases", type=Path)
    ap.add_argument("routes", type=Path)
    ap.add_argument("--max-calls", type=int, default=300)
    ap.add_argument("--literal", type=int, default=2)
    args = ap.parse_args()
    raw_e, raw_r = model_services()
    budget = Budget(args.max_calls)
    embedder, reranker = Embedder(raw_e, budget), Reranker(raw_r, budget)
    routes, note = load_routes(args.routes, raw_e)
    if routes is None:
        raise SystemExit(f"例句没加载：{note}")
    names = {"ai_name": os.environ.get("WEIMIAN_AI_NAME", ""), "user_name": os.environ.get("WEIMIAN_USER_NAME", "")}
    cases = json.loads(args.cases.read_text())
    index = vectors.Index(args.db)
    base = dataclasses.replace(Policy(), floor_all=False)          # 和线上一样（有例句文件时 floor_all=False）
    runs = {"开之前": base, "开之后": dataclasses.replace(base, literal=args.literal)}
    pos = {q: {x for x in v["gold"]} for q, v in cases.items() if v["gold"]}
    neg = [q for q, v in cases.items() if v["gold"] is None]
    result = {}
    for name, policy in runs.items():
        per = {}
        for q in cases:
            per[q] = await recall(args.db, index, embedder, reranker, q, set(), policy, routes, names)
        hits = [q for q, g in pos.items() if set(per[q].selected) & g]
        wrong = [q for q in neg if per[q].selected]
        lit = sum(any(p["why"] == "literal" for p in per[q].detail.get("pool", [])) for q in cases)
        result[name] = per
        print(f"【{name}】命中 {len(hits)}/{len(pos)}，闲聊误召回 {len(wrong)}/{len(neg)}，有字面候选的 {lit} 题；"
              f"累计调用 向量 {budget.embed} 次、重排 {budget.rerank} 次", flush=True)
        for q in wrong:
            print(f"    误召回：{q[:14]}")
    for q in cases:                                # 字面候选的重排分（定 literal_threshold 用）
        lit = result["开之后"][q].detail.get("literal") or {}
        if lit:
            sc = {p["id"]: p.get("rerank") for p in result["开之后"][q].detail.get("pool", [])}
            g = cases[q]["gold"]
            mark = "闲聊" if g is None else ""
            print(f"  字面 {q[:12]} {mark} " + " ".join(
                f"{'*' if g and any(x.endswith(':' + m) for x in g) else ''}{sc.get(m)}" for m in lit))
    a, b = result["开之前"], result["开之后"]
    for q, g in pos.items():
        x, y = bool(set(a[q].selected) & g), bool(set(b[q].selected) & g)
        if x != y:
            print(f"  {'新中' if y else '新漏'}：{q[:14]}")
    print(json.dumps({"embed_calls": budget.embed, "rerank_calls": budget.rerank,
                      "total": budget.embed + budget.rerank}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
