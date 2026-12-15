"""现有重复：离线把有效 Scene 两两比一遍整篇向量，可能是同一件事的记进 duplicate_pairs。

不删、不改记忆本身，只列出来让阿澈有空时一组组处理（memory_stats view=duplicates）。
门槛和写入时查重一样（writes.SAME_TOPIC / SAME_TIME）。
  sudo env PYTHONPATH=. python -m weimian_memory.duplicates --db data_private/weimian-memory.sqlite3
纯 Python 两两比 1200 条约两分钟；有 numpy 几秒。
"""
from __future__ import annotations

import argparse
import json
import operator
import re
import sqlite3
from pathlib import Path

from . import memories, store, vectors
from .writes import SAME_TIME, SAME_TOPIC, near

GROUP_SHOW = 8
# 「像但冲突」：同一类说法、两条写的值不一样（大二/大三、28 岁/29 岁、喜欢/不喜欢同一样东西）。
# 不调模型，只认这几种；认到了在 duplicate_pairs.note 里写清楚，放进同一个待处理列表（不自动改哪条）。
CONFLICT_FLOOR = 0.65                          # 内容像到这个程度才比（和写入时「前情」门槛一样）
FACTS = [
    ("年级", re.compile(r"(?:大|研|高|初)[一二三四五]|博[一二三四五六]")),
    ("年龄", re.compile(r"\d{1,2}岁")),
    ("身高体重", re.compile(r"\d{2,3}(?:cm|厘米|斤|公斤|kg)", re.I)),
]
LIKE = re.compile(r"(不)?(喜欢|爱吃|讨厌)([㐀-鿿A-Za-z]{1,6})")


def conflicts(a: str, b: str) -> list[str]:
    """两段正文里同一类说法值不一样的，返回人能看懂的几句；没有返回空。"""
    out = []
    for name, pattern in FACTS:
        x, y = set(pattern.findall(a)), set(pattern.findall(b))
        if x and y and not (x & y):
            out.append(f"{name}：{'/'.join(sorted(x))} 和 {'/'.join(sorted(y))}")
    likes = {}
    for text, side in ((a, 0), (b, 1)):
        for neg, verb, thing in LIKE.findall(text):
            likes.setdefault((verb if verb != "讨厌" else "喜欢", thing), set()).add((side, bool(neg) != (verb == "讨厌")))
    for (verb, thing), seen in likes.items():
        if {s for s, _ in seen} == {0, 1} and len({v for _, v in seen}) == 2 and len(seen) == 2:
            out.append(f"一条说{verb}{thing}，一条说不{verb}")
    return out[:3]


def scan(path: Path) -> dict:
    with store.reading(path) as conn:
        rows = conn.execute("SELECT m.id, COALESCE(NULLIF(m.date,''), substr(m.created_at,1,10)) AS d, m.body, v.vector "
                            "FROM memories m JOIN vectors v ON v.memory_id=m.id AND v.part=0 "
                            "WHERE m.kind='scene' AND m.status='active' ORDER BY m.id").fetchall()
        linked = {frozenset(r) for r in conn.execute("SELECT a, b FROM relations")}
        known = {frozenset(r) for r in conn.execute("SELECT a, b FROM duplicate_pairs")}
    ids = [r["id"] for r in rows]
    days = [r["d"] for r in rows]
    bodies = [r["body"] for r in rows]
    vecs = [vectors.from_blob(r["vector"]) for r in rows]
    found = []
    if vectors.np is not None and vecs:
        matrix = vectors.np.array(vecs, dtype=vectors.np.float32)
        sims = matrix @ matrix.T
        score = lambda i, j: float(sims[i, j])  # noqa: E731
    else:
        score = lambda i, j: sum(map(operator.mul, vecs[i], vecs[j]))  # noqa: E731
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            s = score(i, j)
            if s < min(SAME_TIME, CONFLICT_FLOOR):
                continue
            pair = frozenset((ids[i], ids[j]))
            if pair in linked or pair in known:
                continue
            clash = conflicts(bodies[i], bodies[j])
            same = s >= SAME_TIME and (s >= SAME_TOPIC or near(days[i], days[j]))
            if same or clash:
                found.append((ids[i], ids[j], s, ("可能冲突：" + "；".join(clash)) if clash else ""))
    with store.transaction(path) as conn:
        conn.executemany("INSERT OR IGNORE INTO duplicate_pairs (a, b, score, status, found_at, note) VALUES (?,?,?,'open',?,?)",
                         [(a, b, s, store.now(), note) for a, b, s, note in found])
    return {"scenes": len(ids), "new_pairs": len(found), "conflicts": sum(bool(f[3]) for f in found)}


def groups(conn: sqlite3.Connection, k: int, skip: set | None = None) -> list[dict]:
    """把还没处理的重复对分组：从最像的一对开始，以其中一条为中心，只收和它直接像的（最多 8 条）。

    不按"A 像 B、B 像 C"一路连下去（真实数据里那样会连出一组 136 条）。没进这一轮的对，
    等这一轮处理完会重新分组出现。
    """
    pairs = conn.execute("SELECT p.a, p.b, p.score, p.note FROM duplicate_pairs p JOIN memories x ON x.id=p.a "
                         "JOIN memories y ON y.id=p.b WHERE p.status='open' AND x.status='active' "
                         "AND y.status='active' ORDER BY p.score DESC, p.a, p.b").fetchall()
    if skip:                                   # 已在最前面单独列出的（advised），这里不再重复
        pairs = [p for p in pairs if frozenset((p[0], p[1])) not in skip]
    neighbors: dict[str, dict[str, float]] = {}
    notes = {frozenset((a, b)): n for a, b, _, n in pairs if n}
    for a, b, s, _ in pairs:
        neighbors.setdefault(a, {})[b] = s
        neighbors.setdefault(b, {})[a] = s
    used: set[str] = set()
    out = []
    for a, b, s, _ in pairs:
        if len(out) >= k:
            break
        if a in used or b in used:
            continue
        seed = a if len(neighbors[a]) >= len(neighbors[b]) else b
        ids = [seed] + [m for m, _ in sorted(neighbors[seed].items(), key=lambda x: -x[1]) if m not in used]
        ids = ids[:GROUP_SHOW]
        used.update(ids)
        rows = conn.execute(f"SELECT * FROM memories WHERE id IN ({','.join('?' * len(ids))}) ORDER BY date, id",
                            ids).fetchall()
        item = {"score": round(s, 3), "size": len(rows), "center": "scene:" + seed,
                "memories": [memories.card(r, preview=80) for r in rows]}
        clash = [f"{x} 和 {y}：{notes[frozenset((x, y))]}" for k, x in enumerate(ids) for y in ids[k + 1:]
                 if frozenset((x, y)) in notes]
        if clash:
            item["conflicts"] = clash[:5]
            item["conflict_note"] = ("这组里有说法对不上的：是情况变了就把旧的标 outdated 并指向新的；"
                                     "是写错了就用 correction 追加纠正；两个都对（说的是不同时候）就关联起来")
        rest = len(neighbors[seed]) + 1 - len(ids)
        if rest > 0:
            item["note"] = f"和中心那条像的还有 {rest} 条，这组处理完会再出现"
        out.append(item)
    return out


# 整理模型先看过的几对（25 对，方案是「附建议、由 AI 自己定」）：放在和库同目录的 dup-advice.json，
# 每项 {a, b, verdict, keep, relation, reason}。只影响 memory_stats view=duplicates 的展示顺序和附带说明，
# 不改记忆、不改 duplicate_pairs；阿澈处理过（这对变 resolved，或有一条不再 active）就自然不再出现。
ADVICE_FILE = "dup-advice.json"
VERDICTS = ("keep_both", "merge", "supersede")


def load_advice(db: Path) -> list[dict]:
    """读建议文件；没有或坏了就当没有（照旧排序）。"""
    try:
        items = json.loads((Path(db).parent / ADVICE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(items, list):
        return []
    return [x for x in items if isinstance(x, dict) and x.get("a") and x.get("b") and x.get("verdict") in VERDICTS]


def suggestion(x: dict) -> str:
    """把模型裁决翻成阿澈能照着用 edit_memory 做的一句话。"""
    a, b = "scene:" + x["a"], "scene:" + x["b"]
    if x["verdict"] == "keep_both":
        how = "说法相反但都对" if x.get("relation") == "contrasts_with" else "相关"
        return f"建议两条都留（不是同一件事，{how}）：在其中一条 edit_memory 的 related_ids 填另一条"
    if x.get("keep") not in ("A", "B"):
        return "模型觉得是同一件事但没说留哪条，你读完自己定"
    keep, old = (a, b) if x["keep"] == "A" else (b, a)
    head = "建议合并（同一件事记了两遍）" if x["verdict"] == "merge" else "建议新的取代旧的（后来情况变了）"
    return f"{head}：留 {keep}；{old} 用 edit_memory 标 status=outdated、replaced_by={keep}"


def advised(conn: sqlite3.Connection, db: Path, k: int) -> list[dict]:
    """有建议、还没处理的对，按建议文件里的顺序，每对附两边全文、建议和理由。"""
    out = []
    for x in load_advice(db):
        if len(out) >= k:
            break
        pair = conn.execute("SELECT score, note FROM duplicate_pairs WHERE status='open' AND "
                            "((a=? AND b=?) OR (a=? AND b=?))", (x["a"], x["b"], x["b"], x["a"])).fetchone()
        rows = {r["id"]: r for r in conn.execute("SELECT * FROM memories WHERE id IN (?, ?) AND status='active'",
                                                  (x["a"], x["b"]))}
        if not pair or len(rows) < 2:
            continue
        cards = []
        for side, mid in (("A", x["a"]), ("B", x["b"])):
            c = memories.card(rows[mid], preview=0)
            c.update(side=side, body=rows[mid]["body"])
            cards.append(c)
        item = {"advised": True, "score": round(pair["score"], 3), "size": 2, "memories": cards,
                "suggestion": suggestion(x), "reason": str(x.get("reason") or "")[:300]}
        if pair["note"]:
            item["conflicts"] = [pair["note"]]
        out.append(item)
    return out


def job(path: Path, hour: int = 6):
    """每天扫一次现有重复（北京时间 hour 点后）。只比库里已有的整篇向量，不调模型、不花钱；
    要排在 link_suggest 前面，关联提议才会跳过已记成可能重复的对。"""
    import asyncio
    from . import scheduler

    async def run() -> dict:
        return await asyncio.to_thread(scan, path)
    return scheduler.Job("duplicates", hour, run)


def main(argv=None):
    parser = argparse.ArgumentParser(description="扫一遍现有 Scene 里可能重复的")
    parser.add_argument("--db", type=Path, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(scan(args.db), ensure_ascii=False))


if __name__ == "__main__":
    main()
