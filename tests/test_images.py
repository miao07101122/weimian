"""图片记忆（需求 12）：写入校验、read 只给描述、缩略图接口要认证、召回带图片描述、没图时召回不变、搜索命中描述。

不用 PIL：测试图是手搭的 JPEG/PNG 文件头（记忆服务本来就只看文件头，不解码）。
"""
import asyncio
import base64
import json
import struct
import zlib

import pytest

from weimian_memory import images, rerank, store, vectors
from weimian_memory.fields import BadRequest, Conflict
from weimian_memory.recall import Policy, recall, seen_text
from tests.test_recall import CountingReranker
from tests.tool_helpers import FakeEmbedder, call, dump, ids, make

PHOTO = "入口那张合照：黑衬衫男性搂着戴金框眼镜的女性，暖色调"     # 含假向量的"入口"方向
SEEN = "一张合照，入口处，黑衬衫男性搂着戴金框眼镜的女性"


def jpeg(w=512, h=384, salt=b""):
    app0 = b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sof = b"\xff\xc0\x00\x11\x08" + h.to_bytes(2, "big") + w.to_bytes(2, "big") + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    return b"\xff\xd8" + app0 + sof + b"\xff\xda\x00\x02" + salt + b"\xff\xd9"


def png(w, h):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IEND", b"")


def img(description=PHOTO, note="", salt=b"", raw=None, **extra):
    data = raw if raw is not None else jpeg(salt=salt)
    return {"thumbnail": base64.b64encode(data).decode(), "description": description, "note": note,
            "attachment_id": "0123456789abcdef0123456789abcdef", **extra}


PLAIN = {"content": "今天吃了火锅，很辣", "tags": ["火锅"], "title": "吃火锅"}


def pictures(tools, memory_id):
    with store.reading(tools.path) as conn:
        return [dict(r) for r in conn.execute("SELECT ordinal, sha256, description, note, vector IS NOT NULL AS v "
                                              "FROM memory_images WHERE memory_id=? ORDER BY ordinal", (memory_id,))]


# ---------- 写入校验 ----------

def test_parse_checks_format_size_count():
    item = images.parse([img()])[0]
    assert (item.mime, item.width, item.height) == ("image/jpeg", 512, 384) and len(item.sha256) == 64
    assert images.parse([img(raw=png(300, 512))])[0].mime == "image/png"
    with_prefix = img()
    with_prefix["thumbnail"] = "data:image/jpeg;base64," + with_prefix["thumbnail"]
    assert images.parse([with_prefix])[0].width == 512
    assert images.parse(None) == [] and images.parse([]) == []
    cases = [
        ("要是数组", "x"),
        ("base64", [{**img(), "thumbnail": "不是base64!!"}]),
        ("JPEG/PNG", [img(raw=b"GIF89a" + b"0" * 20)]),
        ("实际是", [img(mime="image/png")]),
        ("缩略图", [img(raw=jpeg(2000, 1500))]),
        ("太大", [img(salt=b"0" * (images.MAX_BYTES + 10))]),
        ("最多 4", [img(salt=bytes([i])) for i in range(5)]),
        ("description", [img(description="")]),
        ("同一张", [img(), img(note="又一次")]),
        ("attachment_id", [img(attachment_id="../../etc/passwd")]),
        ("thumbnail", [{"description": "x"}]),
    ]
    for message, value in cases:
        with pytest.raises(BadRequest, match=message):
            images.parse(value)
    assert images.parse([img(mime="image/jpg")])[0].mime == "image/jpeg"


def test_rerank_document_unchanged_without_pictures():
    assert rerank.document("scene", "t", "b") == rerank.document("scene", "t", "b", None, []) == "title: t\nbody: b"
    assert rerank.document("scene", "t", "b", None, ["[图1] 合照"]) == "title: t\nimages:\n[图1] 合照\nbody: b"


# ---------- 写入、读 ----------

def test_write_with_image_read_gives_description_not_bytes(tmp_path):
    tools = make(tmp_path)
    arg = img(note="我和她的第一张合照")
    result = call(tools, "write", {**PLAIN, "images": [arg]}, idempotency_key="w1")
    assert result["status"] == "saved" and result["images"] == {"saved": [1], "total": 1}
    scene = result["scene_id"]
    assert [p["v"] for p in pictures(tools, scene)] == [1]                          # 描述的向量写入时就算了
    assert ([PHOTO], False) in tools.embedder.calls
    full = call(tools, "read", {"bucket_id": scene})
    assert full["images"] == [{"n": 1, "description": PHOTO, "note": "我和她的第一张合照", "size": "512×384"}]
    assert "记忆页" in full["images_note"]
    with store.reading(tools.path) as conn:
        receipts = json.dumps([r[0] for r in conn.execute("SELECT result FROM receipts")])
        revision = json.loads(conn.execute("SELECT fields FROM revisions WHERE memory_id=?", (scene,)).fetchone()[0])
    for text in (dump(full), dump(result), receipts):                                # 不把 base64 给模型、不进回执
        assert arg["thumbnail"][:40] not in text and "thumbnail" not in text
    assert revision["images"][0]["n"] == 1 and len(revision["images"][0]["sha256"]) == 16
    # 重试：同一张图同一句备注，看图描述换了几个字也算同一个请求；换了图就是别的内容
    again = call(tools, "write", {**PLAIN, "images": [{**arg, "description": PHOTO + "。"}]}, idempotency_key="w1")
    assert again == result
    with pytest.raises(Conflict):
        call(tools, "write", {**PLAIN, "images": [img(salt=b"x")]}, idempotency_key="w1")


def test_images_follow_decision_on_merge_and_skip(tmp_path):
    tools = make(tmp_path)
    merged = call(tools, "write", {"content": "后来雨停了", "tags": ["雨停"], "decision": "merge", "target_id": "scene_a",
                                   "images": [img()]}, idempotency_key="m1")
    assert merged["scene_id"] == "scene_a" and merged["images"]["saved"] == [1]
    again = call(tools, "write", {"content": "雨又下了", "tags": ["下雨"], "decision": "merge", "target_id": "scene_a",
                                  "images": [img(), img(salt=b"2")]}, idempotency_key="m2")
    assert again["images"] == {"saved": [2], "total": 2, "already_there": [1]}       # 同一张不挂第二次
    skipped = call(tools, "write", {**PLAIN, "decision": "skip", "target_id": "scene_a", "images": [img(salt=b"3")]},
                   idempotency_key="s1")
    assert skipped["status"] == "skipped" and "edit_memory" in skipped["images"]["note"]
    assert len(pictures(tools, "scene_a")) == 2
    first = call(tools, "write", {"content": "下雨天又在楼下躲雨，打雷了", "tags": ["躲雨"], "images": [img(salt=b"5")]},
                 idempotency_key="d1")
    assert first["status"] == "needs_decision"                                        # 先查再存：没存，图也没存
    with store.reading(tools.path) as conn:
        assert conn.execute("SELECT count(*) FROM memory_images").fetchone()[0] == 2


def test_edit_memory_adds_removes_and_caps_images(tmp_path):
    tools = make(tmp_path)
    added = call(tools, "edit_memory", {"id": "scene_a", "reason": "补上合照",
                                        "images": [img(salt=b"1", note="第一张"), img(salt=b"2", note="第二张")]})
    assert added["changed"] == ["images"] and added["revision"] == 3 and added["images"]["total"] == 2
    with pytest.raises(BadRequest, match="最多 4"):
        call(tools, "edit_memory", {"id": "scene_a", "reason": "再加", "images": [img(salt=bytes([i])) for i in b"345"]})
    assert len(pictures(tools, "scene_a")) == 2                                       # 整次没生效
    removed = call(tools, "edit_memory", {"id": "scene_a", "reason": "第一张拍糊了", "remove_images": [1]})
    assert removed["images"] == {"removed": [1]}
    left = pictures(tools, "scene_a")
    assert [(p["ordinal"], p["note"]) for p in left] == [(1, "第二张")]                # 重新连续编号
    swap = call(tools, "edit_memory", {"id": "scene_a", "reason": "换一张", "remove_images": [1],
                                       "images": [img(salt=b"6")]})
    assert swap["images"]["removed"] == [1] and swap["images"]["saved"] == [1]
    for args, error in [({"remove_images": [5]}, BadRequest), ({"remove_images": "1"}, BadRequest),
                        ({"remove_images": []}, BadRequest)]:                         # [] 当没传 → 没有要改的
        with pytest.raises(error):
            call(tools, "edit_memory", {"id": "scene_a", "reason": "x", **args})
    with pytest.raises(BadRequest, match="只有 Scene"):
        call(tools, "edit_memory", {"id": "event_new", "reason": "x", "images": [img()]})
    with pytest.raises(Conflict, match="自我总入口不能挂图片"):
        call(tools, "edit_memory", {"id": "scene_self", "reason": "x", "images": [img()]})
    with pytest.raises(Conflict, match="只能改 title 和 body"):
        call(tools, "edit_memory", {"id": "scene_self", "reason": "x", "remove_images": [1]})
    with store.reading(tools.path) as conn:
        kept = json.loads(conn.execute("SELECT fields FROM revisions WHERE memory_id='scene_a' ORDER BY number DESC")
                          .fetchone()[0])
    assert [p["n"] for p in kept["images"]] == [1]


def test_image_vectors_filled_later_when_embedder_was_down(tmp_path):
    tools = make(tmp_path, broken=True)
    result = call(tools, "write", {**PLAIN, "images": [img()]}, idempotency_key="b1")
    assert "稍后补算" in result["images"]["note"] and pictures(tools, result["scene_id"])[0]["v"] == 0
    tools.embedder = FakeEmbedder()
    out = asyncio.run(vectors.fill_pending(tools.path, tools.embedder))
    assert out["images_filled"] == 1 and pictures(tools, result["scene_id"])[0]["v"] == 1


# ---------- 缩略图接口 ----------

def test_thumbnail_endpoint_requires_auth(tmp_path):
    from tests.test_tools_http import AUTH, client_for
    client, tools = client_for(tmp_path)
    data = jpeg(salt=b"thumb")
    with client:
        written = client.post("/weimian/tools/write", json={**PLAIN, "images": [img(raw=data)]},
                              headers={**AUTH, "Idempotency-Key": "h1"})
        scene = json.loads(written.json()["content"][0]["text"])["scene_id"]
        url = f"/memory/api/images/scene:{scene}/1"
        assert client.get(url).status_code == 401
        assert client.get(url, headers={"Authorization": "Bearer nope"}).status_code == 401
        got = client.get(url, headers=AUTH)
        assert got.status_code == 200 and got.content == data and got.headers["content-type"] == "image/jpeg"
        assert got.headers["x-content-type-options"] == "nosniff"
        assert client.get(url, headers={**AUTH, "If-None-Match": got.headers["etag"]}).status_code == 304
        assert client.get(f"/memory/api/images/{scene}/2", headers=AUTH).status_code == 404
        assert client.get("/memory/api/images/scene_nope/1", headers=AUTH).status_code == 404
        assert "images_vectors_pending" not in client.get("/health").json()
        with store.transaction(tools.path) as conn:
            conn.execute("UPDATE memory_images SET vector=NULL")
        assert client.get("/health").json()["images_vectors_pending"]["count"] == 1


# ---------- 搜索 ----------

def test_search_finds_image_descriptions(tmp_path):
    tools = make(tmp_path)
    call(tools, "edit_memory", {"id": "scene_new", "reason": "补图", "images": [img(note="第一张合照")]})
    by_word = call(tools, "search", {"query": "金框眼镜"})
    assert ids(by_word) == ["scene:scene_new"] and by_word["items"][0]["images"] == "有 1 张图"
    assert "关键词" in by_word["items"][0]["matched"]
    # scene_new 自己没有正文向量（导入时在旧系统队列里），只能靠图片描述那一路向量找到；重排也要看得到描述
    by_vector = call(tools, "search", {"query": "入口"})
    top = by_vector["items"][0]
    assert top["id"] == "scene:scene_new" and "图片" in top["matched"] and "向量" not in top["matched"]
    assert by_vector["found"]["图片"] == 1 and "[图1] " + PHOTO in tools.reranker.calls[-1][1][0]
    page = call(tools, "search", {"query": "", "date_from": "2026-10-31"})
    assert page["items"][0]["images"] == "有 1 张图"


# ---------- 自动召回 ----------

def vision(text=SEEN):
    return {"role": "system", "content": images.VISION_PREFIX + text}


def test_seen_text_only_reads_the_fixed_prefix():
    user = {"role": "user", "content": "[附件:a.jpg](/api/attachments/0123456789abcdef0123456789abcdef?name=a.jpg)"}
    runtime = {"role": "system", "content": "时间", "_weimian_runtime_context": True}
    assert seen_text([user, vision(), runtime], 0) == SEEN
    mixed = {"role": "system", "content": "附件《a.txt》正文：\n随便\n\n" + images.VISION_PREFIX + SEEN}
    assert seen_text([user, mixed], 0) == SEEN                                        # 前面拼着文本附件
    inline = {"role": "system", "content": "附件《a.txt》正文：\n她抄了一句" + images.VISION_PREFIX + "假的"}
    assert seen_text([user, inline], 0) == ""                                         # 文本附件正文里的同样句子不算
    assert seen_text([vision(), user], 1) == ""                                       # 历史里的不算
    assert seen_text([user, {"role": "system", "content": "用户最近分享了小红书链接。" + SEEN}], 0) == ""
    assert seen_text([user, {"role": "system", "content": "用户发送了图片附件，但视觉模型读取失败：x"}], 0) == ""
    assert seen_text([user, {"role": "user", "content": images.VISION_PREFIX + SEEN}], 0) == ""   # 她自己打的字不算
    parts = {"role": "system", "content": [{"type": "text", "text": images.VISION_PREFIX + SEEN}]}
    assert seen_text([user, parts], 0) == SEEN


def with_photo(tmp_path, memory_id="scene_new", note="第一张合照"):
    tools = make(tmp_path)
    call(tools, "edit_memory", {"id": memory_id, "reason": "补图", "images": [img(note=note)]})
    tools.embedder.calls.clear()
    return tools


def go(tools, query, seen="", cooldown=(), policy=Policy()):
    return asyncio.run(recall(tools.path, tools.index, tools.embedder, tools.reranker, query, set(cooldown), policy,
                              seen=seen))


def test_recall_matches_photo_she_sent_and_shows_descriptions(tmp_path):
    tools = with_photo(tmp_path)
    tools.reranker = CountingReranker({"黑衬衫": 0.9})
    out = go(tools, "", seen=SEEN)                                                    # 只发图、没打字
    assert out.status == "matched" and out.selected == ["scene:scene_new"]
    assert "images: 有 1 张图" in out.context and f"[图1] {PHOTO}（第一张合照） ← 和她这轮发的图像" in out.context
    assert tools.embedder.calls == [([SEEN], False)]                                  # 看图结果按文档算
    pool = out.detail["image"]["pool"]
    assert pool[0]["id"] == "scene_new" and pool[0]["image"] == 1 and pool[0]["vector"] > 0.9
    assert out.detail["text_status"] == "empty" and SEEN not in dump(out.detail)
    assert tools.reranker.calls == 1
    # 发图又说话：文字一路和图片一路各重排一次，合在一起取前 2
    tools.reranker = CountingReranker({"黑衬衫": 0.9, "下雨那天": 0.95})
    both = go(tools, "下雨那天", seen=SEEN)
    assert both.selected == ["scene:scene_a", "scene:scene_new"] and tools.reranker.calls == 2
    # 冷却照样管图片这一路
    held = go(tools, "", seen=SEEN, cooldown={"scene:scene_new"})
    assert held.status == "no_match" and held.detail["cooldown"] == ["scene:scene_new"]
    # 不像的图：不进重排
    tools.reranker = CountingReranker({"黑衬衫": 0.9})
    other = go(tools, "", seen="一张下雨天的街景，打着伞")
    assert other.status == "empty" and other.detail["image"]["pool"] == [] and tools.reranker.calls == 0
    # 重排没过门槛（0.70）：不带
    tools.reranker = CountingReranker({"黑衬衫": 0.69})
    assert go(tools, "", seen=SEEN).status == "no_match"


def test_recall_without_picture_is_unchanged(tmp_path):
    """没发图的轮次：就算记忆里挂了图，选谁、分数、送重排的文字、调几次模型都和没有图片功能时一样。"""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    plain, photo = make(tmp_path / "a"), with_photo(tmp_path / "b", memory_id="scene_a")
    plain.embedder.calls.clear()
    for query in ("下雨那天", "事件", "我是谁", "晚安", "入口"):
        for policy in (Policy(), Policy(floor_all=False)):
            a, b = go(plain, query, policy=policy), go(photo, query, policy=policy)
            assert (a.status, a.selected) == (b.status, b.selected)
            strip = lambda d: {k: v for k, v in d.items() if k != "ms"}               # noqa: E731
            assert strip(a.detail) == strip(b.detail) and "image" not in b.detail
            assert a.context == b.context or (b.context.replace(
                f"\nimages: 有 1 张图（缩略图在记忆页，这里是存图时写的描述）\n  [图1] {PHOTO}（第一张合照）", "") == a.context)
    assert plain.embedder.calls == photo.embedder.calls
    assert plain.reranker.calls == photo.reranker.calls                                 # 送重排的文字一字不差
    assert "[图1]" in go(photo, "下雨那天").context                                     # 只是卡片上多了图片说明


def test_turn_with_photo_injects_and_records_without_the_description(tmp_path):
    from weimian_memory.turns import RecallHooks
    from tests.test_turns import MAIN, RUNTIME, rows
    tools = with_photo(tmp_path)
    tools.reranker = CountingReranker({"黑衬衫": 0.9})
    hooks = RecallHooks(tools.path, tools)
    link = "[附件:a.jpg](/api/attachments/0123456789abcdef0123456789abcdef?name=a.jpg)"
    msgs = [{"role": "system", "content": "人设"}, {"role": "user", "content": link}, RUNTIME, vision()]
    sent = asyncio.run(hooks.before(MAIN, msgs))
    assert "[typed_memory ref=scene:scene_new]" in sent[1]["content"] and sent[3] == msgs[3]
    asyncio.run(hooks.after(MAIN, msgs, {"role": "assistant", "content": "是我们那张"}))
    got = rows(tools.path)
    assert len(got) == 1 and json.loads(got[0]["selected"]) == ["scene:scene_new"]
    detail = json.loads(got[0]["detail"])
    assert detail["image"]["pool"][0]["id"] == "scene_new" and SEEN not in got[0]["detail"]
    # 下一轮又发同一张：冷却
    msgs2 = [{"role": "system", "content": "人设"}, {"role": "user", "content": link},
             {"role": "assistant", "content": "是我们那张"}, {"role": "user", "content": link}, RUNTIME, vision()]
    again = asyncio.run(hooks.before(MAIN, msgs2))
    assert "<weimian_live_context>" not in again[3]["content"]


def test_recall_skips_picture_embedding_when_no_image_vectors(tmp_path):
    tools = make(tmp_path)
    out = go(tools, "", seen=SEEN)
    assert out.status == "empty" and tools.embedder.calls == [] and "还没有" in out.detail["image"]["note"]
