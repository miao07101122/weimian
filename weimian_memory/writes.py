"""写入：先查再存（对账、防重复），以及 write / promote / edit 三个工具的落库逻辑。

第一次调用找到同话题或同时段的旧记忆 → 不存，返回候选让阿澈选 decision；
第二次带 decision 才存。没找到就直接存。向量模型不可用时照样存，只是没查重（结果里会说）。
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import date as calendar_date

from . import images, memories, store, vectors
from .fields import BadRequest, Conflict
from .text import MAX_EMBED_CHARS, digest, embed_text

# 11-01 用真实数据定的（eval/calibrate_dedupe.py）：113 条"Event→Scene"当新写入，
# ≥0.85 只有 10 次冒候选（≥0.90 基本都是同一天重复存了两遍）；同一天前后 ≥0.75 有 24 次，≥0.65 有 54 次（太吵）。
SAME_TOPIC = 0.82   # 不管哪天，这么像就拿出来比（旧模型 0.85；11-12 换 qwen3.7-text-embedding 按新旧对照改，eval/calibrate_vectors.py）
SAME_TIME = 0.71    # 日期前后 1 天内，这么像就拿出来比（旧模型 0.75）
NEAR_DAYS = 1
SHOW = 3
EARLIER = 0.65      # 存好后提示「前情」：比这像、日期更早的旧记忆（自己估的，比查重门槛低一截；用着太多/太少再调）
EARLIER_SHOW = 2
EARLIER_NOTE = "这几条更早的记忆可能是这件事的前情；真有关就用 edit_memory 的 related_ids 连上，无关就不用管。"
OPTIONS = {
    "new": "确实是另一件事，新存一条",
    "merge": "合并进 target_id 那条（新内容接在它后面，原文都留着）",
    "replace": "新存一条，把 target_id 那条标成已过时并指向新的",
    "both": "说法有出入、拿不准（比如她自己的事）：两条都留并互相关联，记得在聊天里问她",
    "skip": "不存（已经记过了）",
}


def near(a: str | None, b: str | None) -> bool:
    try:
        return abs((calendar_date.fromisoformat(a) - calendar_date.fromisoformat(b)).days) <= NEAR_DAYS
    except (TypeError, ValueError):
        return False


async def similar(path, index: vectors.Index, vector, date: str | None, exclude: tuple[str, ...] = ()) -> list[dict]:
    body, _ = await asyncio.to_thread(index.best, vector)   # 纯 Python 算余弦要几百毫秒，别卡住网关
    with store.reading(path) as conn:
        return pick_similar(conn, body, date, exclude)


def pick_similar(conn: sqlite3.Connection, body: dict, date: str | None, exclude: tuple[str, ...]) -> list[dict]:
    hits = {m: s for m, (s, _) in body.items() if s >= SAME_TIME and m not in exclude}
    if not hits:
        return []
    rows = conn.execute(f"SELECT * FROM memories WHERE kind='scene' AND status='active' "
                        f"AND id IN ({','.join('?' * len(hits))})", list(hits)).fetchall()
    out = []
    pictures = images.counts(conn, [r["id"] for r in rows])
    for row in sorted(rows, key=lambda r: -hits[r["id"]]):
        same_topic, same_time = hits[row["id"]] >= SAME_TOPIC, near(date, row["date"] or row["created_at"][:10])
        if same_topic or same_time:
            out.append({**memories.card(row, score=hits[row["id"]], preview=300, pictures=pictures.get(row["id"], 0)),
                        "why": "内容很像" if same_topic else "同一段时间、内容相近"})
    return out[:SHOW]


async def earlier(path, index: vectors.Index, vector, date: str | None, exclude: set[str]) -> list[dict]:
    """存好以后给 1~2 条可能是前情的旧记忆（只给标题、日期、ref；不调模型，用写入时已经算好的向量）。"""
    if vector is None:
        return []
    body, _ = await asyncio.to_thread(index.best, vector)
    hits = {m: s for m, (s, _) in body.items() if s >= EARLIER and m not in exclude}
    if not hits:
        return []
    with store.reading(path) as conn:
        linked = {r[0] for r in conn.execute(
            f"SELECT b FROM relations WHERE a IN ({','.join('?' * len(exclude))}) UNION "
            f"SELECT a FROM relations WHERE b IN ({','.join('?' * len(exclude))})", [*exclude, *exclude])} \
            if exclude else set()
        rows = conn.execute(f"SELECT * FROM memories WHERE kind='scene' AND status='active' AND pinned=0 "
                            f"AND id IN ({','.join('?' * len(hits))})", list(hits)).fetchall()
    out = []
    for row in sorted(rows, key=lambda r: -hits[r["id"]]):
        when = row["date"] or row["created_at"][:10]
        if row["id"] in linked or (date and (when >= date or near(date, when))):
            continue
        out.append({"ref": memories.ref(row), "title": row["title"], "date": when})
    return out[:EARLIER_SHOW]


def needs_decision(candidates: list[dict]) -> dict:
    return {"status": "needs_decision", "saved": False, "candidates": candidates, "options": OPTIONS,
            "note": "找到可能是同一件事的旧记忆，这次没存。比一比再带上 decision（和 target_id）重新调用；"
                    "以原话为准，拿不准的别硬改。"}


async def embed_new(tools, body: str):
    """算新正文的整篇向量（查重和存向量用同一个，不多花一次）。失败返回 None 和说明。"""
    if tools.embedder is None:
        return None, "向量没配置，这次没查重"
    try:
        return (await tools.embedder.embed([embed_text("scene", body)], query=False))[0], None
    except Exception as exc:
        return None, f"向量暂时不可用（{type(exc).__name__}），这次没查重，向量稍后补算"


def receipt(conn: sqlite3.Connection, key: str, request_hash: str) -> dict | None:
    row = conn.execute("SELECT request_hash, result FROM receipts WHERE key=?", (key,)).fetchone()
    if row is None:
        return None
    if row[0] != request_hash:
        raise Conflict("同一个 Idempotency-Key 已经用来写过别的内容")
    return json.loads(row[1])


def put_receipt(conn: sqlite3.Connection, key: str, request_hash: str, result: dict) -> None:
    conn.execute("INSERT INTO receipts VALUES (?,?,?,?)", (key, request_hash, store.dumps(result), store.now()))


def target_scene(conn: sqlite3.Connection, target_id: str | None, decision: str):
    if not target_id:
        raise BadRequest(f"decision={decision} 要带 target_id（候选里那条的 id）")
    row = memories.resolve(conn, target_id)
    if row["kind"] != "scene" or row["status"] != "active":
        raise BadRequest("target_id 要是一条有效的 Scene")
    return row


def save(conn: sqlite3.Connection, *, memory_id: str, decision: str, target_id: str | None, values: dict,
         vector, origin: str, actor: str, source_event_id: str | None, pictures: list | None = None) -> dict:
    """按 decision 落库，返回 {scene_id, decision, …}。values 已经检查过。

    pictures：images.parse 过的图（向量已在库外算好）。merge 挂到 target 上，new/replace/both 挂到新的上，skip 不存。
    先挂图再写修订，修订记录里就有这次的图。
    """
    target = None
    if decision in ("merge", "replace", "both") or (decision == "skip" and target_id):
        target = target_scene(conn, target_id, decision)
    if decision == "skip":
        out = {"scene_id": target["id"] if target else None, "decision": "skip"}
        if pictures:
            out["images"] = {"saved": [], "note": "没存，图片也没挂；要挂到已有那条上用 edit_memory 的 images"}
        return out
    pics = None
    if decision == "merge":
        if pictures:
            pics = images.attach(conn, target["id"], pictures)
        stamp = values.get("date") or store.now()[:10]
        body = target["body"].rstrip() + f"\n\n## 补充（{stamp}）\n" + values["body"]
        cues = list(dict.fromkeys(json.loads(target["cues"]) + values["cues"]))[:8]
        moods = list(dict.fromkeys(json.loads(target["moods"]) + values["moods"]))
        changes = {"body": body, "cues": cues, "moods": moods, **({"title": values["retitle"]} if values.get("retitle") else {})}
        memories.update(conn, target["id"], changes, reason=f"合并：{values['title'][:40]}", actor=actor)   # retitle：合并时顺手改正旧标题
        scene_id = target["id"]
    else:
        if pictures:
            pics = images.attach(conn, memory_id, pictures)
        memories.insert_scene(conn, memory_id, title=values["title"], body=values["body"], date=values.get("date"),
                              moods=values["moods"], cues=values["cues"], milestone=values["milestone"],
                              importance=values.get("importance"), source_event_id=source_event_id,
                              origin=origin, actor=actor, extra=values.get("extra") or {})
        text = embed_text("scene", values["body"])
        if vector is not None and len(text) <= MAX_EMBED_CHARS:
            conn.execute("INSERT INTO vectors VALUES (?,?,?,?,?)", (memory_id, 0, "", digest(text), vectors.to_blob(vector)))
            conn.execute("INSERT INTO vector_state VALUES (?,?,?)",
                         (memory_id, vectors.source_hash("scene", values["body"], values["cues"]), store.now()))
            vectors.bump(conn)
        vectors.queue(conn, memory_id)   # cue 和长文分段稍后补算
        if decision == "replace":
            memories.update(conn, target["id"], {"status": "outdated", "replaced_by": memory_id},
                            reason=f"被新记忆替代：{values['title'][:40]}", actor=actor)
            memories.link(conn, memory_id, target["id"], "updates", "新版替代旧版", actor)
        elif decision == "both":
            memories.link(conn, memory_id, target["id"], "conflicts", "两条说法有出入，待她确认", actor)
        scene_id = memory_id
    for other in values["related_ids"]:
        memories.link(conn, scene_id, memories.resolve(conn, other)["id"], "related", "", actor)
    memories.reindex(conn, scene_id)
    out = {"scene_id": scene_id, "decision": decision}
    if pics:
        out["images"] = pics
    return out
