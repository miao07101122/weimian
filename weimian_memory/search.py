"""主动搜索和按日期翻（阿澈调 search_memory_direct 时用）。

和自动召回不一样：这里向量、cue、关键词、图片描述几路各自找候选（关键词找到的不需要向量也排得上），
字段是真筛选；有重排就按重排分排序并去掉明显不相关的，没有就按几路名次融合（RRF）。
挂了图的记忆：图片描述也进关键词索引、单独一路向量，送重排时带上描述，卡片上写"有 N 张图"。
自动召回更保守，在 recall.py 里（第 3 步）。
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import sqlite3
from dataclasses import dataclass, field

from . import images, memories, rawindex, rerank, store
from .text import FILLER, fts_query

log = logging.getLogger(__name__)
VECTOR_FLOOR = 0.40      # 向量分低于这个的不进候选（10-27 测试里闲聊最高约 0.45，答案大多 >0.5）
RERANK_FLOOR = 0.40      # 主动搜索的重排下限，明显无关的不给（旧模型 0.30；qwen3.7-text-rerank 分数偏高，提一点）；自动召回门槛在 recall.py
POOL = 40


@dataclass
class Filters:
    kinds: tuple[str, ...] = ("scene",)       # 11-22 去掉事件层后只有 Scene
    statuses: tuple[str, ...] = ("active", "outdated")
    date_from: str | None = None
    date_to: str | None = None
    moods: list[str] = field(default_factory=list)
    speaker: str | None = None
    favorite: bool = False        # 只看收藏的
    unprompted: bool = False      # 自动召回用：标了「别主动想起」的不算

    def where(self) -> tuple[str, list]:
        sql = [f"m.kind IN ({','.join('?' * len(self.kinds))})", f"m.status IN ({','.join('?' * len(self.statuses))})"]
        params: list = [*self.kinds, *self.statuses]
        day = "COALESCE(NULLIF(m.date,''), substr(m.created_at,1,10))"
        if self.date_from:
            sql.append(f"{day} >= ?")
            params.append(self.date_from)
        if self.date_to:
            sql.append(f"{day} <= ?")
            params.append(self.date_to + "\uffff")   # 允许 2026-10 这样的前缀
        for mood in self.moods:
            sql.append("EXISTS (SELECT 1 FROM json_each(m.moods) WHERE value=?)")
            params.append(mood)
        if self.favorite:
            sql.append("m.favorite = 1")
        if self.unprompted:
            sql.append("m.quiet = 0")
        if self.speaker:
            # 旧的手填摘句（quotes）或挂在这条记忆上的原话证据里有这个人说的话（11-22 起原话都挂在 Scene 自己身上）
            sql.append("(EXISTS (SELECT 1 FROM quotes q WHERE q.memory_id=m.id AND q.speaker=?) "
                       "OR EXISTS (SELECT 1 FROM evidence e WHERE e.active=1 AND e.role=? AND e.memory_id=m.id))")
            params += [self.speaker, self.speaker]
        return " AND ".join(sql), params


def allowed(conn: sqlite3.Connection, filters: Filters) -> set[str]:
    where, params = filters.where()
    return {r[0] for r in conn.execute(f"SELECT m.id FROM memories m WHERE {where}", params)}


def keyword(conn: sqlite3.Connection, query: str, ok: set[str], days: list[str] | None = None) -> list[str]:
    """days：日期记号（rawindex.parse 给的 d20261104 / m202611），只在主动搜索时给；自动召回不给，和以前一样。"""
    q = query
    for word in FILLER:
        q = q.replace(word, " ")
    match = " OR ".join(x for x in (fts_query(q), " OR ".join(f'"{d}"' for d in days or ())) if x)
    if not match:
        return []
    rows = conn.execute("SELECT memory_id FROM memory_terms WHERE memory_terms MATCH ? "
                        "ORDER BY bm25(memory_terms, 0, 3.0, 1.0, 2.0) LIMIT 500", (match,))
    return [r[0] for r in rows if r[0] in ok]


def rrf(*ranks: list[str], k: int = 60) -> list[str]:
    score: dict[str, float] = {}
    for rank in ranks:
        for i, memory_id in enumerate(rank[:50]):
            score[memory_id] = score.get(memory_id, 0.0) + 1 / (k + i + 1)
    return sorted(score, key=score.get, reverse=True)


async def search(path, index, embedder, reranker, query: str, filters: Filters, k: int, *,
                 said: int = 0, names: dict | None = None) -> dict:
    """said：原话一路最多给几段（0=不搜原话）。"""
    notes: list[str] = []
    _, days = rawindex.parse(query)
    with store.reading(path) as conn:
        ok = allowed(conn, filters)
        kw = keyword(conn, query, ok, days)
    vec, cue, pic, part_of = [], [], [], {}
    if embedder is None:
        notes.append("向量没配置，只按关键词找")
    else:
        try:
            qv = (await embedder.embed([query], query=True))[0]
            body, cues = await asyncio.to_thread(index.best, qv)
            vec = sorted((m for m in body if m in ok and body[m][0] >= VECTOR_FLOOR), key=lambda m: -body[m][0])
            cue = sorted((m for m in cues if m in ok and cues[m] >= VECTOR_FLOOR), key=lambda m: -cues[m])
            part_of = {m: body[m][1] for m in vec}
            with store.reading(path) as conn:      # 图片描述单独一路（没有图时是空的，排序和原来一样）
                shots = images.best(conn, qv, ok)
            pic = sorted((m for m in shots if shots[m][0] >= VECTOR_FLOOR), key=lambda m: -shots[m][0])
        except Exception as exc:  # 向量挂了也能按关键词搜
            log.warning("搜索时向量失败：%s", type(exc).__name__)
            notes.append("向量暂时不可用，只按关键词找")
    channels: dict[str, list[str]] = {}
    for name, rank in (("向量", vec[:20]), ("cue", cue[:10]), ("关键词", kw[:15]), ("图片", pic[:10])):
        for memory_id in rank:
            channels.setdefault(memory_id, []).append(name)
    pool = [m for m in rrf(vec, cue, kw, pic) if m in channels][:POOL]
    scores: dict[str, float] = {}
    if pool and reranker is not None:
        with store.reading(path) as conn:
            rows = {r["id"]: r for r in conn.execute(
                f"SELECT * FROM memories WHERE id IN ({','.join('?' * len(pool))})", pool)}
            passage = {m: conn.execute("SELECT text FROM vectors WHERE memory_id=? AND part=?",
                                       (m, part_of[m])).fetchone() for m in pool if part_of.get(m)}
            pics = images.of(conn, pool)
        docs = [rerank.document(rows[m]["kind"], rows[m]["title"], rows[m]["body"],
                                passage[m][0] if passage.get(m) else None, images.summary(pics.get(m))) for m in pool]
        try:
            scores = dict(zip(pool, await reranker.score(query, docs)))
            pool = sorted((m for m in pool if scores[m] >= RERANK_FLOOR), key=lambda m: -scores[m])
        except Exception as exc:
            log.warning("搜索时重排失败：%s", type(exc).__name__)
            notes.append("重排暂时不可用，按向量和关键词的名次排")
            scores = {}
    picked = pool[:k]
    with store.transaction(path) as conn:
        rows = {r["id"]: r for r in conn.execute(
            f"SELECT * FROM memories WHERE id IN ({','.join('?' * len(picked))})", picked)} if picked else {}
        memories.record_hits(conn, picked, "search")
        count = images.counts(conn, picked)
    items = [memories.card(rows[m], score=scores.get(m), matched=channels.get(m), pictures=count.get(m, 0))
             for m in picked]
    result = {"query": query, "items": items,
              "found": {"向量": len(vec), "cue": len(cue), "关键词": len(kw), "图片": len(pic), "候选": len(channels)}}
    if said:
        try:
            await asyncio.to_thread(rawindex.sync, path)        # 导入/补录进来、还没建索引的原话先补上
            raw = await asyncio.to_thread(rawindex.search, path, query, k=said, names=names,
                                          date_from=filters.date_from, date_to=filters.date_to)
        except Exception as exc:
            log.warning("搜原话失败：%s", type(exc).__name__)
            raw = {"items": [], "found": 0}
            notes.append("原话暂时搜不了")
        result["found"]["原话"] = raw["found"]
        if raw["items"]:
            result["said"] = raw["items"]
    if not items and not result.get("said"):
        result["note"] = "没找到相关记忆；可以换个说法、去掉日期筛选，或者用 read_chat_history 查聊天原文"
    if notes:
        result["notes"] = notes
    return result


def browse(path, filters: Filters, k: int, cursor: str | None, newest_first: bool) -> dict:
    """不给 query：按记忆日期翻（日期线）。"""
    where, params = filters.where()
    day = "COALESCE(NULLIF(m.date,''), substr(m.created_at,1,10))"
    if cursor:
        try:
            last_day, last_id = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
        except Exception:
            from .fields import BadRequest
            raise BadRequest("cursor 不对，用上一页返回的 next_cursor") from None
        where += f" AND ({day}, m.id) {'<' if newest_first else '>'} (?, ?)"
        params += [last_day, last_id]
    order = "DESC" if newest_first else "ASC"
    with store.reading(path) as conn:
        rows = conn.execute(f"SELECT m.*, {day} AS d FROM memories m WHERE {where} "
                            f"ORDER BY d {order}, m.id {order} LIMIT ?", (*params, k + 1)).fetchall()
        count = images.counts(conn, [r["id"] for r in rows[:k]])
    items = [memories.card(r, preview=60, pictures=count.get(r["id"], 0)) for r in rows[:k]]
    out = {"items": items, "has_more": len(rows) > k}
    if len(rows) > k:
        last = rows[k - 1]
        out["next_cursor"] = base64.urlsafe_b64encode(json.dumps([last["d"], last["id"]]).encode()).decode()
    return out
