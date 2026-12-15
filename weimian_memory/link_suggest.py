"""清单 14「记忆关联由系统提议」：系统只提议、不自动连。

用库里已有的整篇向量两两比（不调模型、不花钱）：像到 LOW 以上、又没像到「可能重复」（那些进 duplicate_pairs）、
还没连过、也没被拒过的，记进 link_suggestions。阿澈用 memory_stats(view=links) 看，真有关就用 edit_memory 的
related_ids 连上（连上自动算处理过）；她在记忆页「重复 → 可能有关」能连上或说「无关」。每天扫一次，一次最多新提 MAX_NEW 对。
"""
from __future__ import annotations

import operator

from . import memories, store, vectors
from .writes import SAME_TIME

LOW = 0.65
MAX_NEW = 30
SCHEMA = """
CREATE TABLE IF NOT EXISTS link_suggestions (
  a TEXT NOT NULL, b TEXT NOT NULL, score REAL NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','linked','dismissed')),
  found_at TEXT NOT NULL, done_at TEXT NOT NULL DEFAULT '', actor TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (a, b)
);
"""


def scan(path, *, max_new: int = MAX_NEW) -> dict:
    with store.reading(path) as conn:
        rows = conn.execute("SELECT m.id, v.vector FROM memories m JOIN vectors v ON v.memory_id=m.id AND v.part=0 "
                            "WHERE m.kind='scene' AND m.status='active' AND m.pinned=0 ORDER BY m.id").fetchall()
        skip = {frozenset(r) for r in conn.execute("SELECT a, b FROM relations")}
        skip |= {frozenset(r) for r in conn.execute("SELECT a, b FROM duplicate_pairs")}
        skip |= {frozenset(r) for r in conn.execute("SELECT a, b FROM link_suggestions")}
    ids = [r["id"] for r in rows]
    vecs = [vectors.from_blob(r["vector"]) for r in rows]
    if vectors.np is not None and vecs:
        sims = vectors.np.array(vecs, dtype=vectors.np.float32)
        sims = sims @ sims.T
        score = lambda i, j: float(sims[i, j])  # noqa: E731
    else:
        score = lambda i, j: sum(map(operator.mul, vecs[i], vecs[j]))  # noqa: E731
    found = []
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            s = score(i, j)
            if LOW <= s < SAME_TIME and frozenset((ids[i], ids[j])) not in skip:
                found.append((s, ids[i], ids[j]))
    found.sort(reverse=True)
    found = found[:max_new]
    with store.transaction(path) as conn:
        conn.executemany("INSERT OR IGNORE INTO link_suggestions (a, b, score, found_at) VALUES (?,?,?,?)",
                         [(a, b, s, store.now()) for s, a, b in found])
    return {"scenes": len(ids), "new": len(found)}


def open_items(conn, k: int = 20) -> list[dict]:
    rows = conn.execute("SELECT s.*, x.title AS ta, y.title AS tb FROM link_suggestions s JOIN memories x ON x.id=s.a "
                        "JOIN memories y ON y.id=s.b WHERE s.status='open' AND x.status='active' AND y.status='active' "
                        "ORDER BY s.score DESC LIMIT ?", (k,)).fetchall()
    return [{"a": "scene:" + r["a"], "a_title": r["ta"], "b": "scene:" + r["b"], "b_title": r["tb"],
             "score": round(r["score"], 3)} for r in rows]


def mark_linked(conn, a: str, ids: list[str], actor: str) -> None:
    """edit_memory 连了关联后调：这些对算处理过。"""
    for b in ids:
        x, y = sorted((a, b))
        conn.execute("UPDATE link_suggestions SET status='linked', done_at=?, actor=? WHERE a=? AND b=? AND status='open'",
                     (store.now(), actor, x, y))


def decide(path, a: str, b: str, *, link: bool, actor: str = "page") -> dict:
    from .fields import BadRequest
    with store.transaction(path) as conn:
        ra, rb = memories.resolve(conn, a), memories.resolve(conn, b)
        x, y = sorted((ra["id"], rb["id"]))
        if conn.execute("SELECT 1 FROM link_suggestions WHERE a=? AND b=?", (x, y)).fetchone() is None:
            raise BadRequest("没有这对提议")
        if link:
            memories.link(conn, x, y, "related", "", actor)
            memories.update(conn, ra["id"], {}, reason="连上系统提议的关联", actor=actor, force=True)
        conn.execute("UPDATE link_suggestions SET status=?, done_at=?, actor=? WHERE a=? AND b=?",
                     ("linked" if link else "dismissed", store.now(), actor, x, y))
    return {"status": "linked" if link else "dismissed"}
