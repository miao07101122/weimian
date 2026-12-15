"""工具测试共用：从假旧库导入一个库，配上假的向量和重排模型（不联网、不花钱）。"""
from __future__ import annotations

import asyncio
import json

from weimian_memory import importer, simplify, vectors
from weimian_memory.text import tokens
from weimian_memory.tools import MemoryTools
from tests.fake_legacy import build

# 假向量：四个方向，和 fake_legacy 里导入的向量对应（scene_a=下雨、event_new=事件、scene_self 分段=身份）
AXES = [("雨", "伞", "打雷"), ("事件",), ("入口",), ("身份", "我是谁")]


class FakeEmbedder:
    model = "fake"

    def __init__(self, broken: bool = False):
        self.calls, self.broken = [], broken

    async def embed(self, texts, *, query):
        if self.broken:
            raise vectors.EmbeddingError("向量模型返回 HTTP 503")
        self.calls.append((list(texts), query))
        out = []
        for t in texts:
            raw = [0.01 + sum(t.count(w) for w in axis) for axis in AXES]
            out.append(vectors.normalize(raw))
        return out


class FakeReranker:
    model = "fake-rerank"

    def __init__(self):
        self.calls = []

    async def score(self, query, documents):
        self.calls.append((query, list(documents)))
        q = set(tokens(query))
        return [len(q & set(tokens(d))) / max(1, len(q)) for d in documents]


def make(tmp_path, *, embedder=True, reranker=True, broken=False) -> MemoryTools:
    db, idx = build(tmp_path)
    out = tmp_path / "memory.sqlite3"
    importer.run(db, idx, out)
    simplify.migrate(out)                 # 11-22 去掉事件层：导入的旧库先迁一遍，和线上一样
    return MemoryTools(out, FakeEmbedder(broken) if embedder else None, FakeReranker() if reranker else None,
                       fill_on_write=False)


def call(tools: MemoryTools, name: str, args: dict | None = None, **kw) -> dict:
    return asyncio.run(tools.call(name, args or {}, **kw))


def ids(result: dict) -> list[str]:
    return [item["id"] for item in result["items"]]


def dump(value) -> str:
    return json.dumps(value, ensure_ascii=False)
