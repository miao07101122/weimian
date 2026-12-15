"""记忆页上改库的操作：改记忆留历史、标过时/归档/恢复、沉淀选入/跳过、处理写重了的、整理失败的段重试、写请求只认同源 JSON。"""
import asyncio
import json
import time

import pytest

from weimian_memory import store
from weimian_memory.llm import FakeLLM
from weimian_memory.tools import MemoryTools
from tests.memory_page_demo import MAIN, TOKEN, client

AUTH = {"Authorization": f"Bearer {TOKEN}"}
HOME = {**AUTH, "Origin": "https://weimian.example", "X-Weimian-Browser-Host": "weimian.example"}


@pytest.fixture
def demo(tmp_path):
    c, db = client(tmp_path)
    with c:
        yield c, db


def row(db, sql, *args):
    with store.reading(db) as conn:
        return conn.execute(sql, args).fetchone()


def post(c, url, body):
    return c.post(url, json=body, headers=HOME)


def test_writes_only_accept_same_origin_json(demo):
    c, _ = demo
    url = "/memory/api/memories/s_rain/status"
    assert c.post(url, json={"status": "archived"}, headers={**AUTH, "Origin": "https://evil.example",
                                                             "X-Weimian-Browser-Host": "weimian.example"}).status_code == 403
    assert c.post(url, content="status=archived", headers={**HOME, "Content-Type": "application/x-www-form-urlencoded"}
                  ).status_code == 403
    assert row(demo[1], "SELECT status FROM memories WHERE id='s_rain'")[0] == "active"
    assert c.post(url, json={"status": "active"}, headers=AUTH).status_code == 200     # 没有 Origin（服务端调用）也行
    assert c.post(url, content=b"not json", headers={**HOME, "Content-Type": "application/json"}).status_code == 400


def test_edit_keeps_history_and_reindexes(demo):
    c, db = demo
    before = c.get("/memory/api/memories/s_noodle", headers=AUTH).json()
    r = post(c, "/memory/api/memories/s_noodle/edit", {
        "revision": before["revision"], "reason": "她说其实是第二次视频教的", "title": "她视频教我做葱油拌面",
        "date": "2026-08-09", "moods": "温暖，好笑，想念", "milestone": "", "cues": "葱油拌面\n熬葱油\n小火",
        "body": before["body"] + "后来我学会了。"})
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved["revision"] == before["revision"] + 1
    assert sorted(saved["changed"]) == ["body", "cues", "date", "moods", "title"] and "reindex" not in saved
    after = c.get("/memory/api/memories/s_noodle", headers=AUTH).json()
    assert after["title"] == "她视频教我做葱油拌面" and after["moods"] == ["温暖", "好笑", "想念"] and after["date"] == "2026-08-09"
    assert "quotes" not in after and row(db, "SELECT count(*) FROM quotes WHERE memory_id='s_noodle'")[0] == 2
    assert row(db, "SELECT 1 FROM vector_pending WHERE memory_id='s_noodle'")                # 正文变了，排队重算向量
    assert row(db, "SELECT count(*) FROM memory_terms WHERE memory_terms MATCH '\"小火\"' AND memory_id='s_noodle'")[0] == 1
    rev = row(db, "SELECT actor, reason FROM revisions WHERE memory_id='s_noodle' ORDER BY number DESC")
    assert tuple(rev) == ("page", "她说其实是第二次视频教的")
    h = c.get("/memory/api/memories/s_noodle/history", headers=AUTH).json()
    top = h["items"][0]
    assert top["number"] == saved["revision"] and top["actor"] == "page"
    labels = {x["label"] for x in top["changes"]}
    assert {"标题", "正文", "日期", "情绪", "想起它的说法"} <= labels
    body = next(x for x in top["changes"] if x["field"] == "body")["diff"]
    assert ["add", "后来我学会了。"] in body
    page = c.get("/memory/m/s_noodle/history", headers=AUTH).text
    assert "小满（记忆页）" in page and "她说其实是第二次视频教的" in page and "<ins>后来我学会了。</ins>" in page
    # 别处（AI 或整理）刚改过：带旧 revision 会 409，不覆盖
    stale = post(c, "/memory/api/memories/s_noodle/edit", {"revision": before["revision"], "reason": "x", "title": "y"})
    assert stale.status_code == 409 and "新版本" in stale.json()["detail"]


def test_edit_validation(demo):
    c, _ = demo
    url = "/memory/api/memories/s_noodle/edit"
    assert post(c, url, {"title": "新标题"}).status_code == 400                                    # 没写原因
    assert "没有改动" in post(c, url, {"title": "她教我做葱油拌面", "reason": "看看"}).json()["detail"]
    assert post(c, url, {"title": "", "reason": "x"}).status_code == 400
    assert post(c, url, {"date": "8月8日", "reason": "x"}).status_code == 400
    assert post(c, url, {"cues": "", "reason": "x"}).status_code == 400                             # 原来有说法，不能清空
    assert post(c, url, {"quotes": [{"speaker": "cat", "text": "喵"}], "reason": "x"}).status_code == 400
    assert post(c, "/memory/api/memories/nope/edit", {"title": "x", "reason": "x"}).status_code == 404
    assert post(c, "/memory/api/memories/e_old/edit", {"title": "x", "reason": "x"}).status_code == 409
    # 身份入口：AI 的工具改不了，记忆页可以
    assert post(c, "/memory/api/memories/s_self/edit", {"body": "我是阿澈，会记错也会改。", "reason": "她改的"}).status_code == 200
    # Event 只改标题/正文/日期，别的字段不认
    r = post(c, "/memory/api/memories/e_parcel/edit", {"title": "等那本书的快递", "moods": "着急", "reason": "标题更清楚"})
    assert r.json()["changed"] == ["title"]


def test_outdated_archive_and_restore(demo):
    c, db = demo
    url = "/memory/api/memories/s_noodle2b/status"
    r = post(c, url, {"status": "outdated", "replaced_by": "scene:s_noodle2a", "reason": "写重了"})
    assert r.status_code == 200 and r.json()["changed"] == ["replaced_by", "status"]
    d = c.get("/memory/api/memories/s_noodle2b", headers=AUTH).json()
    assert d["status"] == "outdated" and d["replaced_by"]["id"] == "s_noodle2a"
    assert row(db, "SELECT type FROM relations WHERE a='s_noodle2a' AND b='s_noodle2b'")[0] == "updates"
    assert row(db, "SELECT status FROM duplicate_pairs WHERE a='s_noodle2a' AND b='s_noodle2b'")[0] == "resolved"
    assert row(db, "SELECT status FROM duplicate_pairs WHERE a='s_noodle' AND b='s_noodle2b'")[0] == "resolved"
    listed = c.get("/memory/api/memories", params={"q": "葱油"}, headers=AUTH).json()["items"]
    assert "s_noodle2b" not in [i["id"] for i in listed]                     # 默认只列有效的
    # AI 的搜索还能搜到，标着已过时
    tools = MemoryTools(db)
    found = asyncio.run(tools.call("search", {"query": "葱油", "status": "outdated"}))
    assert [i["status"] for i in found["items"]] == ["已过时"]
    assert post(c, url, {"status": "archived"}).json()["status"] == "archived"
    assert post(c, url, {"status": "active"}).status_code == 200
    d = c.get("/memory/api/memories/s_noodle2b", headers=AUTH).json()
    assert d["status"] == "active" and "replaced_by" not in d
    history = c.get("/memory/api/memories/s_noodle2b/history", headers=AUTH).json()["items"]
    assert [i["reason"] for i in history[:3]] == ["在记忆页恢复", "在记忆页归档", "写重了"]
    assert {"label": "状态", "old": "已归档", "new": "有效"}.items() <= history[0]["changes"][0].items()
    assert post(c, url, {"status": "outdated", "replaced_by": "s_noodle2b"}).status_code == 400   # 不能指向自己
    assert post(c, url, {"status": "outdated", "replaced_by": "nope"}).status_code == 400
    assert post(c, url, {"status": "superseded"}).status_code == 400
    assert post(c, "/memory/api/memories/e_old/status", {"status": "active"}).status_code == 409


def test_duplicates_keep_one_or_mark_as_different(demo):
    c, db = demo
    groups = c.get("/memory/api/duplicates", headers=AUTH).json()["groups"]
    noodles = next(g for g in groups if "s_noodle" in [i["id"] for i in g["items"]])
    ids = [i["id"] for i in noodles["items"]]
    assert sorted(ids) == ["s_noodle", "s_noodle2a", "s_noodle2b"]
    r = post(c, "/memory/api/duplicates/keep", {"keep": "s_noodle", "ids": ids})
    assert r.status_code == 200 and sorted(r.json()["outdated"]) == ["s_noodle2a", "s_noodle2b"]
    for other in ("s_noodle2a", "s_noodle2b"):
        assert tuple(row(db, "SELECT status, replaced_by FROM memories WHERE id=?", other)) == ("outdated", "s_noodle")
    assert row(db, "SELECT count(*) FROM duplicate_pairs WHERE status='open' AND 's_noodle2b' IN (a, b)")[0] == 0
    left = c.get("/memory/api/duplicates", headers=AUTH).json()["groups"]
    assert not any("s_noodle" in [i["id"] for i in g["items"]] for g in left)
    moon = next(g for g in left if "s_moon" in [i["id"] for i in g["items"]])
    r = post(c, "/memory/api/duplicates/separate", {"ids": [i["id"] for i in moon["items"]], "center": moon["center"]})
    assert r.status_code == 200
    assert row(db, "SELECT type FROM relations WHERE a='s_moon' AND b='s_song'")[0] == "related"
    assert row(db, "SELECT status FROM duplicate_pairs WHERE a='s_moon' AND b='s_song'")[0] == "resolved"
    assert post(c, "/memory/api/duplicates/keep", {"keep": "s_noodle2a", "ids": ids}).status_code == 409   # 已经过时了
    assert post(c, "/memory/api/duplicates/keep", {"ids": ids}).status_code == 400
    assert post(c, "/memory/api/duplicates/separate", {"ids": ["s_moon"]}).status_code == 400


def failed_segment(c):
    items = c.get("/memory/api/organize", headers=AUTH).json()["items"]
    assert len(items) == 1 and items[0]["found"] and len(items[0]["sample"]) == 6
    return items[0]


def wait_for(c, segment_id, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        items = {i["id"]: i for i in c.get("/memory/api/organize", headers=AUTH).json()["items"]}
        if segment_id not in items or not items[segment_id]["running"]:
            return items.get(segment_id)
        time.sleep(0.05)
    raise AssertionError("重试没跑完")


def test_retry_failed_segment(demo):
    c, db = demo
    seg = failed_segment(c)
    llm = c.app.state.memory_page_retrier.llm
    llm.replies = [json.dumps({"events": [{"action": "new", "title": "先抱抱再讲道理", "body": "她问我是不是又在讲道理。",
                                           "evidence": [1, 2, 3, 4, 5, 6], "importance": 4}]}, ensure_ascii=False)]
    r = post(c, "/memory/api/organize/retry", {"id": seg["id"]})
    assert r.status_code == 202 and r.json()["status"] == "running"
    assert wait_for(c, seg["id"]) is None                                       # 不在失败列表里了
    done = row(db, "SELECT status, attempts, events FROM organize_segments WHERE id=?", seg["id"])
    assert done["status"] == "done" and done["attempts"] == 4                     # 已经试过 3 次也能手动再试
    new_id = json.loads(done["events"])[0]           # 11-22 起写成待处理的稿，不直接存成记忆
    got = row(db, "SELECT title, status, raw_ids FROM drafts WHERE id=?", new_id)
    assert got["title"] == "先抱抱再讲道理" and got["status"] == "pending" and len(json.loads(got["raw_ids"])) == 6
    assert AI_NAME_IN(llm.calls[0]["system"])
    assert post(c, "/memory/api/organize/retry", {"id": seg["id"]}).status_code == 409          # 不是失败的了
    assert post(c, "/memory/api/organize/retry", {"id": "nope"}).status_code == 400
    assert "没有整理失败的段" in c.get("/memory/organize", headers=AUTH).text


def AI_NAME_IN(system):
    return "阿澈" in system and "小满" in system


def test_retry_that_fails_again_and_guards(demo):
    c, db = demo
    seg = failed_segment(c)
    c.app.state.memory_page_retrier.llm.replies = ["先分析一下……", "还是不给 JSON"]
    assert post(c, "/memory/api/organize/retry", {"id": seg["id"]}).status_code == 202
    again = wait_for(c, seg["id"])
    assert again and again["attempts"] == 4 and "JSON" in again["error"]
    with store.transaction(db) as conn:
        conn.execute("INSERT OR REPLACE INTO meta VALUES ('job:organize', ?)", (store.dumps({"status": "running"}),))
    r = post(c, "/memory/api/organize/retry", {"id": seg["id"]})
    assert r.status_code == 409 and "自动整理正在跑" in r.json()["detail"]


def test_retry_needs_an_organizer_model(tmp_path):
    c, _ = client(tmp_path, organizer=False)
    with c:
        seg = failed_segment(c)
        r = c.post("/memory/api/organize/retry", json={"id": seg["id"]}, headers=HOME)
        assert r.status_code == 409 and "停用或没配模型" in r.json()["detail"]
        page = c.get("/memory/organize", headers=AUTH).text
        assert "不能重试" in page and "disabled" in page
