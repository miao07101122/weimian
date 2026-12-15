"""图片记忆（需求 12）：Scene 挂图片，图是记忆的一部分，不是单独的图库。

- 阿澈写/改记忆时自己挑聊天里的哪几张（不自动抓）。Home 读附件、缩成长边约 512 的 JPEG、让看图模型写一段描述，
  连同缩略图（base64）一起传过来；这里不调看图模型、不解码图片，只核对格式、大小、尺寸。
- 每条最多 4 张，单张 ≤200KB；description 单独算一个文字向量（存在 memory_images.vector，不进 vectors 表）。
- 给模型看的（read / 搜索 / 召回卡片）只有描述和"有 N 张图"，不放 base64；缩略图给记忆页，走要认证的接口。
- 自动召回：她这轮发了图，Home 先让看图模型描述（本轮末尾那条 system 消息，固定前缀 VISION_PREFIX），
  拿这段描述和记忆里的图片描述比（文字向量，两边都按文档算），像的几条进重排，照样过 0.75（recall.py）。
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import logging
import operator
import re
import sqlite3
from dataclasses import dataclass

from . import store
from .fields import BadRequest

log = logging.getLogger(__name__)

MAX_BYTES = 200 * 1024     # 单张缩略图（解码后）
MAX_PER_MEMORY = 4
MAX_EDGE = 1024            # 长边超过这个就不是缩略图了（Home 缩到 512）
MAX_DESCRIPTION = 2000     # 看图模型 max_tokens 1200，正常几百字
MAX_NOTE = 200
SUMMARY_CHARS = 300        # 送重排时每张图的描述最多多少字
MIME = {"image/jpeg", "image/png"}
# Home backend/chat/service.py _attachment_context 写死的前缀，只认这一段
VISION_PREFIX = "以下是视觉模型对用户本轮图片附件的真实读取结果。请结合它回复，不要声称看到了结果之外的细节：\n"
_ATTACHMENT_ID = re.compile(r"^[0-9A-Za-z_-]{1,64}$")
_DATA_URL = re.compile(r"^data:image/[a-z+.-]+;base64,", re.IGNORECASE)


# ---------- 格式核对（不解码，只看文件头） ----------

def sniff(data: bytes) -> tuple[str, int, int] | None:
    """返回（mime, 宽, 高）；不是 PNG/JPEG 或读不出尺寸返回 None。"""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24 and data[12:16] == b"IHDR":
        return "image/png", int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:3] != b"\xff\xd8\xff":
        return None
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        if marker == 0xFF:                      # 填充字节
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        length = int.from_bytes(data[i + 2:i + 4], "big")
        # SOF0..SOF15，除了 DHT(C4)/JPG(C8)/DAC(CC)
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            if i + 9 > len(data):
                return None
            return "image/jpeg", int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
        if length < 2:
            return None
        i += 2 + length
    return None


@dataclass
class Item:
    data: bytes
    mime: str
    width: int
    height: int
    sha256: str
    description: str
    note: str
    attachment_id: str
    vector: object = None


def _text(item: dict, key: str, n: int, limit: int, required: bool) -> str:
    value = item.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise BadRequest(f"images 第 {n} 张缺 {key}")
        return ""
    if not isinstance(value, str):
        raise BadRequest(f"images 第 {n} 张的 {key} 要是文字")
    value = value.strip()
    if len(value) > limit:
        raise BadRequest(f"images 第 {n} 张的 {key} 太长（最多 {limit} 字）")
    return value


def parse(value) -> list[Item]:
    """检查 images 参数：[{thumbnail: base64, description, note?, attachment_id?, mime?}]，最多 4 张。"""
    if value is None or value == []:
        return []
    if not isinstance(value, list):
        raise BadRequest("images 要是数组")
    if len(value) > MAX_PER_MEMORY:
        raise BadRequest(f"images 一条记忆最多 {MAX_PER_MEMORY} 张")
    out: list[Item] = []
    for n, item in enumerate(value, 1):
        if not isinstance(item, dict):
            raise BadRequest(f"images 第 {n} 张要是对象（thumbnail、description）")
        raw = item.get("thumbnail")
        if not isinstance(raw, str) or not raw.strip():
            raise BadRequest(f"images 第 {n} 张缺 thumbnail（缩略图 base64）")
        raw = _DATA_URL.sub("", raw.strip())
        if len(raw) > (MAX_BYTES * 4) // 3 + 1024:   # 解码前先挡掉明显太大的
            raise BadRequest(f"images 第 {n} 张太大（缩略图最多 {MAX_BYTES // 1024}KB）")
        try:
            data = base64.b64decode("".join(raw.split()), validate=True)
        except (binascii.Error, ValueError):
            raise BadRequest(f"images 第 {n} 张的 thumbnail 不是有效的 base64") from None
        if not data:
            raise BadRequest(f"images 第 {n} 张是空的")
        if len(data) > MAX_BYTES:
            raise BadRequest(f"images 第 {n} 张太大（{len(data) // 1024}KB，缩略图最多 {MAX_BYTES // 1024}KB）")
        found = sniff(data)
        if found is None:
            raise BadRequest(f"images 第 {n} 张不是 JPEG/PNG")
        mime, width, height = found
        declared = str(item.get("mime") or "").strip().lower().replace("image/jpg", "image/jpeg")
        if declared and declared != mime:
            raise BadRequest(f"images 第 {n} 张写的是 {declared[:30]}，实际是 {mime}")
        if not (width and height):
            raise BadRequest(f"images 第 {n} 张读不出尺寸")
        if max(width, height) > MAX_EDGE:
            raise BadRequest(f"images 第 {n} 张是 {width}×{height}，只存缩略图（长边 ≤{MAX_EDGE}）")
        attachment = _text(item, "attachment_id", n, 64, False)
        if attachment and not _ATTACHMENT_ID.match(attachment):
            raise BadRequest(f"images 第 {n} 张的 attachment_id 格式不对")
        sha = hashlib.sha256(data).hexdigest()
        if any(o.sha256 == sha for o in out):
            raise BadRequest(f"images 第 {n} 张和前面的是同一张图")
        out.append(Item(data, mime, width, height, sha, _text(item, "description", n, MAX_DESCRIPTION, True),
                        _text(item, "note", n, MAX_NOTE, False), attachment))
    return out


def fingerprint(items: list[Item]) -> list[list[str]]:
    """幂等用：同一张图 + 同一句备注算同一个请求（描述是看图模型写的，重试时可能有字不一样）。"""
    return [[i.sha256, i.note] for i in items]


async def embed(embedder, items: list[Item]) -> str | None:
    """算描述的向量（存库前，库外面算）。失败不挡写入，留空稍后补，返回说明。"""
    if not items:
        return None
    if embedder is None:
        return "向量没配置，图片描述暂时只能按关键词搜到"
    try:
        vecs = await embedder.embed([i.description for i in items], query=False)
    except Exception as exc:
        return f"向量暂时不可用（{type(exc).__name__}），图片描述的向量稍后补算"
    for item, vec in zip(items, vecs):
        item.vector = vec
    return None


# ---------- 库 ----------

def attach(conn: sqlite3.Connection, memory_id: str, items: list[Item]) -> dict:
    """挂到这条记忆后面。已经挂过的同一张图跳过；超过 4 张报错（在事务里，整次调用回滚）。"""
    from .vectors import to_blob
    have = {r[0] for r in conn.execute("SELECT sha256 FROM memory_images WHERE memory_id=?", (memory_id,))}
    new = [i for i in items if i.sha256 not in have]
    count = len(have)
    if count + len(new) > MAX_PER_MEMORY:
        raise BadRequest(f"这条记忆已经有 {count} 张图，最多 {MAX_PER_MEMORY} 张；要换图先用 edit_memory 的 remove_images 删掉旧的")
    start = (conn.execute("SELECT max(ordinal) FROM memory_images WHERE memory_id=?", (memory_id,)).fetchone()[0] or 0) + 1
    saved = []
    for n, item in enumerate(new, start):
        conn.execute("INSERT INTO memory_images (memory_id, ordinal, mime, width, height, bytes, sha256, data, "
                     "description, note, attachment_id, vector, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (memory_id, n, item.mime, item.width, item.height, len(item.data), item.sha256, item.data,
                      item.description, item.note, item.attachment_id,
                      to_blob(item.vector) if item.vector is not None else None, store.now()))
        saved.append(n)
    out = {"saved": saved, "total": count + len(new)}
    skipped = [n for n, i in enumerate(items, 1) if i.sha256 in have]
    if skipped:
        out["already_there"] = skipped     # 传进来的第几张已经挂在这条上了
    return out


def remove(conn: sqlite3.Connection, memory_id: str, ordinals) -> list[int]:
    """删掉第几张（read 里的 n），剩下的重新连续编号。"""
    if not isinstance(ordinals, list) or not ordinals or not all(
            isinstance(n, int) and not isinstance(n, bool) for n in ordinals):
        raise BadRequest("remove_images 要是图片序号数组（read 结果里 images 的 n）")
    have = [r[0] for r in conn.execute("SELECT ordinal FROM memory_images WHERE memory_id=? ORDER BY ordinal",
                                       (memory_id,))]
    missing = sorted(set(ordinals) - set(have))
    if missing:
        raise BadRequest(f"这条记忆没有第 {missing[0]} 张图（现在有 {len(have)} 张）")
    gone = sorted(set(ordinals))
    conn.executemany("DELETE FROM memory_images WHERE memory_id=? AND ordinal=?", [(memory_id, n) for n in gone])
    for new, old in enumerate([n for n in have if n not in gone], 1):   # 从小到大挪，不会撞主键
        if new != old:
            conn.execute("UPDATE memory_images SET ordinal=? WHERE memory_id=? AND ordinal=?", (new, memory_id, old))
    return gone


def listing(conn: sqlite3.Connection, memory_id: str) -> list[dict]:
    """read 用：描述、备注、尺寸，不带图片本身。"""
    return [{"n": r[0], "description": r[1], **({"note": r[2]} if r[2] else {}), "size": f"{r[3]}×{r[4]}"}
            for r in conn.execute("SELECT ordinal, description, note, width, height FROM memory_images "
                                  "WHERE memory_id=? ORDER BY ordinal", (memory_id,))]


def of(conn: sqlite3.Connection, ids) -> dict[str, list[dict]]:
    """卡片、重排用：{memory_id: [{n, description, note}]}，没有图的不在里面。"""
    ids = list(ids)
    if not ids:
        return {}
    out: dict[str, list[dict]] = {}
    for r in conn.execute(f"SELECT memory_id, ordinal, description, note FROM memory_images "
                          f"WHERE memory_id IN ({','.join('?' * len(ids))}) ORDER BY memory_id, ordinal", ids):
        out.setdefault(r[0], []).append({"n": r[1], "description": r[2], "note": r[3]})
    return out


def counts(conn: sqlite3.Connection, ids) -> dict[str, int]:
    ids = list(ids)
    if not ids:
        return {}
    return dict(conn.execute(f"SELECT memory_id, count(*) FROM memory_images "
                             f"WHERE memory_id IN ({','.join('?' * len(ids))}) GROUP BY memory_id", ids).fetchall())


def snapshot(conn: sqlite3.Connection, memory_id: str) -> list[dict]:
    """修订记录里留一份"当时挂了哪几张"（只记指纹和备注，不存图）。"""
    return [{"n": r[0], "sha256": r[1][:16], **({"note": r[2]} if r[2] else {})}
            for r in conn.execute("SELECT ordinal, sha256, note FROM memory_images WHERE memory_id=? ORDER BY ordinal",
                                  (memory_id,))]


def terms(conn: sqlite3.Connection, memory_id: str) -> list[str]:
    """关键词索引用：描述和备注。"""
    return [t for r in conn.execute("SELECT description, note FROM memory_images WHERE memory_id=? ORDER BY ordinal",
                                    (memory_id,)) for t in r if t]


def thumbnail(conn: sqlite3.Connection, memory_id: str, ordinal: int):
    return conn.execute("SELECT mime, data, sha256 FROM memory_images WHERE memory_id=? AND ordinal=?",
                        (memory_id, ordinal)).fetchone()


def summary(pics: list[dict] | None, limit: int = SUMMARY_CHARS) -> list[str]:
    """送重排的一行行图片说明。"""
    return [f"[图{p['n']}] {p['description'][:limit]}" + (f"（{p['note']}）" if p.get("note") else "")
            for p in pics or []]


# ---------- 向量 ----------

def has_vectors(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM memory_images WHERE vector IS NOT NULL LIMIT 1").fetchone() is not None


def best(conn: sqlite3.Connection, query, allowed: set[str]) -> dict[str, tuple[float, int]]:
    """每条记忆里和 query 最像的那张图：{memory_id: (分, 第几张)}。图不多，每次直接从库里读。"""
    from .vectors import from_blob
    out: dict[str, tuple[float, int]] = {}
    for memory_id, ordinal, blob in conn.execute(
            "SELECT memory_id, ordinal, vector FROM memory_images WHERE vector IS NOT NULL"):
        if memory_id not in allowed:
            continue
        v = from_blob(blob)
        if len(v) != len(query):          # 换过向量模型的旧向量，不比
            continue
        s = sum(map(operator.mul, v, query))
        if s > out.get(memory_id, (-2.0, 0))[0]:
            out[memory_id] = (s, ordinal)
    return out


async def fill_pending(path, embedder, *, limit: int = 32) -> dict:
    """补算还没有向量的图片描述（写入时向量模型不可用的）。失败留着，/health 能看到。"""
    from .vectors import EmbeddingError, to_blob
    with store.reading(path) as conn:
        rows = conn.execute("SELECT memory_id, ordinal, sha256, description FROM memory_images "
                            "WHERE vector IS NULL ORDER BY created_at LIMIT ?", (limit,)).fetchall()
    if not rows or embedder is None:
        return {"images_pending": len(rows)}
    try:
        vecs = await embedder.embed([r[3] for r in rows], query=False)
    except EmbeddingError as exc:
        with store.transaction(path) as conn:
            conn.executemany("UPDATE memory_images SET vector_error=? WHERE memory_id=? AND ordinal=?",
                             [(str(exc)[:200], r[0], r[1]) for r in rows])
        log.warning("图片描述向量没算成：%s", exc)
        return {"images_pending": len(rows), "images_error": str(exc)[:80]}
    with store.transaction(path) as conn:
        for r, vec in zip(rows, vecs):    # 按 sha256 对：算的时候被删/重新编号了也不会写错
            conn.execute("UPDATE memory_images SET vector=?, vector_error='' WHERE memory_id=? AND sha256=? "
                         "AND vector IS NULL", (to_blob(vec), r[0], r[2]))
    return {"images_filled": len(rows)}   # 图片向量每次从库里读（best），不用让内存里的向量表重读
