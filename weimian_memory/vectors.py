"""向量：存取、调向量模型、按余弦找最近的。

向量存 float32、已归一化，所以点积就是余弦。几千条 × 4096 维常驻内存约 70MB；
有 numpy 就用（部署镜像里装），没有就用纯 Python（测试和小数据够用）。
"""
from __future__ import annotations

import json
import logging
import math
import operator
import sqlite3
import threading
from array import array
from dataclasses import dataclass
from typing import Iterable, Protocol

import httpx

from . import store
from .text import MAX_EMBED_CHARS, digest, embed_text, passages

try:  # pragma: no cover - 测试镜像里没有 numpy
    import numpy as np
except ImportError:  # pragma: no cover
    np = None

log = logging.getLogger(__name__)

# 问题向量的指令（Instruct/Query 格式），沿用原后端的向量配置：导入的向量就是按它算的，改了新旧向量就对不上
QUERY_INSTRUCTION = "Given a memory search query, retrieve relevant long-term memory passages."


def normalize(values: Iterable[float]) -> array:
    v = array("f", values)
    n = math.sqrt(sum(x * x for x in v))
    if not n or not math.isfinite(n):
        raise ValueError("向量长度为 0 或不是有限数")
    return array("f", (x / n for x in v))


def to_blob(v: array) -> bytes:
    return v.tobytes()


def from_blob(b: bytes) -> array:
    v = array("f")
    v.frombytes(b)
    return v


class Embedder(Protocol):
    model: str

    async def embed(self, texts: list[str], *, query: bool) -> list[array]:
        ...


class EmbeddingError(RuntimeError):
    """向量模型调用失败；message 只写类型，不带响应内容和密钥。"""


@dataclass
class HttpEmbedder:
    """OpenAI 兼容的 /embeddings（地址和模型名由配置决定）。dimensions 不为空就传给模型。"""
    base_url: str
    model: str
    api_key: str
    client: httpx.AsyncClient | None = None
    batch: int = 32
    dimensions: int | None = None

    async def embed(self, texts: list[str], *, query: bool) -> list[array]:
        # 问题加上指令后整体截到 12000 字，沿用原后端的截断方式，保证导入的向量能直接复用（自由活动的唤醒提示有 3 万多字）
        prepared = [(f"Instruct: {QUERY_INSTRUCTION}\nQuery: {t}" if query else t)[:MAX_EMBED_CHARS] for t in texts]
        out: list[array] = []
        client = self.client or httpx.AsyncClient()
        try:
            for start in range(0, len(prepared), self.batch):
                chunk = prepared[start:start + self.batch]
                try:
                    response = await client.post(self.base_url.rstrip("/") + "/embeddings", timeout=60,
                                                 headers={"Authorization": f"Bearer {self.api_key}"},
                                                 json={"model": self.model, "input": chunk, "encoding_format": "float",
                                                       **({"dimensions": self.dimensions} if self.dimensions else {})})
                except httpx.HTTPError as exc:
                    raise EmbeddingError(f"向量模型连不上（{type(exc).__name__}）") from None
                if response.status_code != 200:
                    raise EmbeddingError(f"向量模型返回 HTTP {response.status_code}")
                data = sorted(response.json().get("data") or [], key=lambda item: item["index"])
                if len(data) != len(chunk):
                    raise EmbeddingError("向量模型返回条数不对")
                out.extend(normalize(item["embedding"]) for item in data)
        finally:
            if self.client is None:
                await client.aclose()
        return out


# ---------- 库里的向量 ----------

def parts_for(kind: str, body: str, cues: list[str]) -> list[tuple[int, str]]:
    """一条记忆要算哪些向量：整篇 part=0（太长就不算整篇）、分段 1..、cue -1..。"""
    text = embed_text(kind, body).strip()
    out: list[tuple[int, str]] = []
    if text and len(text) <= MAX_EMBED_CHARS:
        out.append((0, text))
    out += [(i + 1, p) for i, p in enumerate(passages(text))]
    out += [(-(i + 1), c) for i, c in enumerate(cues) if c.strip()]
    return out


def queue(conn: sqlite3.Connection, memory_id: str) -> None:
    conn.execute("INSERT INTO vector_pending (memory_id, queued_at) VALUES (?, ?) "
                 "ON CONFLICT(memory_id) DO UPDATE SET queued_at=excluded.queued_at, attempts=0, last_error=''",
                 (memory_id, store.now()))


def source_hash(kind: str, body: str, cues: list[str]) -> str:
    """向量对应的内容指纹：正文（去掉附注）+ cues。标题不进向量（沿用原后端的约定，和导入的向量保持一致）。"""
    return digest(store.dumps([embed_text(kind, body), cues]))


def stale_parts(conn: sqlite3.Connection, memory_id: str) -> tuple[list[tuple[int, str]], set[int], str | None]:
    """返回（要算的 part 和文字，要删的旧 part，算完后记下的指纹）。

    指纹对得上：只补缺的 cue（导入时没有 cue 向量的）；分段沿用原来的切法，不重算。
    指纹对不上（改过正文或 cues）：全部重算，旧的全删。
    """
    row = conn.execute("SELECT kind, body, cues FROM memories WHERE id=?", (memory_id,)).fetchone()
    have = {r[0] for r in conn.execute("SELECT part FROM vectors WHERE memory_id=?", (memory_id,))}
    if row is None:
        return [], have, None
    cues = json.loads(row["cues"])
    wanted = parts_for(row["kind"], row["body"], cues)
    fingerprint = source_hash(row["kind"], row["body"], cues)
    state = conn.execute("SELECT source_hash FROM vector_state WHERE memory_id=?", (memory_id,)).fetchone()
    if state and state[0] == fingerprint:
        # 指纹对得上：缺的 cue 补上；分段整组看，一段都没有才按自己的切法补（导入的分段沿用原后端的切法，保持原样）
        has_passages = any(p > 0 for p in have)
        todo = [(p, t) for p, t in wanted
                if (p < 0 and p not in have) or (p == 0 and 0 not in have) or (p > 0 and not has_passages)]
        return todo, set(), fingerprint
    return wanted, have - {part for part, _ in wanted}, fingerprint


async def fill_pending(path, embedder: Embedder | None, *, limit: int = 50) -> dict:
    """把排队的记忆算好向量。失败的留在队列里并记下原因类型，状态在 /health 能看到。"""
    if embedder is None:
        return {"status": "disabled"}
    with store.reading(path) as conn:
        ids = [r[0] for r in conn.execute("SELECT memory_id FROM vector_pending ORDER BY queued_at LIMIT ?", (limit,))]
    done, failed = 0, False
    for memory_id in ids:
        with store.reading(path) as conn:
            todo, drop, fingerprint = stale_parts(conn, memory_id)
        try:
            vecs = await embedder.embed([t for _, t in todo], query=False) if todo else []
        except EmbeddingError as exc:
            with store.transaction(path) as conn:
                conn.execute("UPDATE vector_pending SET attempts=attempts+1, last_error=? WHERE memory_id=?",
                             (str(exc)[:200], memory_id))
            log.warning("向量没算成 memory=%s: %s", memory_id, exc)
            failed = True
            break  # 供应商出问题时别把整条队列都试一遍
        with store.transaction(path) as conn:
            if stale_parts(conn, memory_id)[2] != fingerprint:
                continue  # 算的时候又被改了：留在队列里，下次按新内容算
            for part in drop:
                conn.execute("DELETE FROM vectors WHERE memory_id=? AND part=?", (memory_id, part))
            for (part, text), vec in zip(todo, vecs):
                conn.execute("INSERT OR REPLACE INTO vectors VALUES (?,?,?,?,?)",
                             (memory_id, part, text, digest(text), to_blob(vec)))
            if fingerprint is None:
                conn.execute("DELETE FROM vector_state WHERE memory_id=?", (memory_id,))
            else:
                conn.execute("INSERT OR REPLACE INTO vector_state VALUES (?,?,?)", (memory_id, fingerprint, store.now()))
            conn.execute("DELETE FROM vector_pending WHERE memory_id=?", (memory_id,))
            bump(conn)
        done += 1
    with store.reading(path) as conn:
        remaining = conn.execute("SELECT count(*) FROM vector_pending").fetchone()[0]
    out = {"status": "ok" if remaining == 0 else "pending", "done": done, "remaining": remaining}
    if not failed:   # 图片描述的向量（写入时没算成的）顺便补；刚失败过就等下一轮
        from .images import fill_pending as fill_images
        out.update({k: v for k, v in (await fill_images(path, embedder)).items() if v})
    return out


def bump(conn: sqlite3.Connection) -> None:
    """向量变了：让内存里的缓存下次重新读。"""
    conn.execute("INSERT INTO meta VALUES ('vector_generation', '1') "
                 "ON CONFLICT(key) DO UPDATE SET value=CAST(value AS INTEGER)+1")


class Index:
    """内存里的向量表，按 vector_generation 判断要不要重读。"""

    def __init__(self, path):
        self.path = path
        self.generation = None
        self.data: tuple[list[tuple[str, int]], list[array], object] = ([], [], None)
        self.lock = threading.Lock()

    def _load(self, conn: sqlite3.Connection) -> None:
        row = conn.execute("SELECT value FROM meta WHERE key='vector_generation'").fetchone()
        generation = row[0] if row else "0"
        if generation == self.generation:
            return
        with self.lock:
            if generation == self.generation:
                return
            ids, rows = [], []
            for r in conn.execute("SELECT memory_id, part, vector FROM vectors ORDER BY memory_id, part"):
                ids.append((r[0], r[1]))
                rows.append(from_blob(r[2]))
            if rows and len({len(v) for v in rows}) > 1:
                # 换向量模型重算的过程中新旧维度混着：只留最多的那种，另一种当没有（换完就一致了）
                from collections import Counter
                dim = Counter(len(v) for v in rows).most_common(1)[0][0]
                keep = [i for i, v in enumerate(rows) if len(v) == dim]
                ids, rows = [ids[i] for i in keep], [rows[i] for i in keep]
            self.data = (ids, rows, np.array(rows, dtype=np.float32) if np is not None and rows else None)
            self.generation = generation

    def best(self, query: array) -> tuple[dict[str, tuple[float, int]], dict[str, float]]:
        """返回（每条记忆整篇/分段里最高的分和是哪一段，每条记忆 cue 里最高的分）。"""
        with store.reading(self.path) as conn:
            self._load(conn)
        ids, rows, matrix = self.data
        if not rows or len(rows[0]) != len(query):   # 库里的向量和这次问题不是同一个模型算的
            return {}, {}
        if matrix is not None:
            sims = (matrix @ np.array(query, dtype=np.float32)).tolist()
        else:
            sims = [sum(map(operator.mul, row, query)) for row in rows]
        body: dict[str, tuple[float, int]] = {}
        cue: dict[str, float] = {}
        for (memory_id, part), s in zip(ids, sims):
            if part < 0:
                if s > cue.get(memory_id, -2.0):
                    cue[memory_id] = s
            elif s > body.get(memory_id, (-2.0, 0))[0]:
                body[memory_id] = (s, part)
        return body, cue

    def vector_of(self, memory_id: str, part: int = 0) -> array | None:
        with store.reading(self.path) as conn:
            row = conn.execute("SELECT vector FROM vectors WHERE memory_id=? AND part=?", (memory_id, part)).fetchone()
        return from_blob(row[0]) if row else None

    def scores(self, query: array, *, cues: bool = False) -> dict[str, float]:
        body, cue = self.best(query)
        return cue if cues else {k: v[0] for k, v in body.items()}
