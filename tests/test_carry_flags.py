"""11-13 清单落地：随身的事（keep_in_mind）、三个标记（收藏/别主动想起/不准确）和纠正、写入提示前情、记忆页随身。"""
from datetime import datetime, timedelta

import pytest

from weimian_memory import carry, store
from weimian_memory.carry import BEIJING
from weimian_memory.fields import BadRequest, Conflict
from weimian_memory.search import Filters, allowed
from tests.tool_helpers import call, make
from tests.memory_page_demo import TOKEN, client

NOW = datetime(2026, 11, 19, 10, 0, tzinfo=BEIJING)
AUTH = {"Authorization": f"Bearer {TOKEN}"}
HOME = {**AUTH, "Origin": "https://weimian.example", "X-Weimian-Browser-Host": "weimian.example"}


def test_keep_in_mind_add_dedupe_block_and_sweep(tmp_path):
    tools = make(tmp_path)
    path = tools.path
    note = carry.tool(path, {"action": "add", "kind": "note", "text": "她这周出差去上海"}, now=NOW)["item"]
    assert note["until"] == "2026-11-22"
    again = carry.tool(path, {"action": "add", "kind": "note", "text": "她这周出差去上海了"}, now=NOW)
    assert again["status"] == "exists"
    promise = carry.tool(path, {"action": "add", "kind": "promise", "text": "弄完跟她说", "due": "2026-11-19 09:00"},
                         now=NOW)["item"]
    concern = carry.tool(path, {"action": "add", "kind": "concern", "text": "六级成绩出来没"}, now=NOW)["item"]
    with store.reading(path) as conn:
        text = carry.block(conn, NOW)
    assert "到点了" in text and promise["id"] in text and "出差" in text and "还没问过" in text
    carry.tool(path, {"action": "asked", "id": concern["id"]}, now=NOW)
    carry.tool(path, {"action": "close", "id": promise["id"], "outcome": "说了"}, now=NOW)
    later = NOW + timedelta(days=30)
    left = carry.tool(path, {"action": "list"}, now=later)["items"]
    assert left == []                                   # 便利贴过期撤了，挂念 21 天没动静淡了
    closed = {c["id"]: c for c in carry.tool(path, {"action": "list", "status": "closed"}, now=later)["items"]}
    assert closed[promise["id"]]["outcome"] == "说了" and closed[note["id"]]["status"] == "dropped"
    with pytest.raises(BadRequest):
        carry.tool(path, {"action": "add", "kind": "promise", "text": "没时间的约定"}, now=NOW)


def test_keep_in_mind_is_a_tool(tmp_path):
    tools = make(tmp_path)
    out = call(tools, "keep_in_mind", {"action": "add", "kind": "concern", "text": "她感冒好了没"})
    assert out["status"] == "saved" and call(tools, "keep_in_mind", {})["items"][0]["text"] == "她感冒好了没"


def test_edit_memory_flags_and_correction_keep_original(tmp_path):
    tools = make(tmp_path)
    with store.reading(tools.path) as conn:
        before = conn.execute("SELECT body FROM memories WHERE id='scene_a'").fetchone()[0]
    # 11-22 精简：标记只留收藏；quiet / doubt 照收不报错，但不再改
    out = call(tools, "edit_memory", {"id": "scene_a", "reason": "她说日期不对", "quiet": True, "favorite": True,
                                      "doubt": "不是九月，是十月", "correction": "她说是十月一号，不是九月。"})
    assert set(out["changed"]) == {"favorite", "body"}
    with store.reading(tools.path) as conn:
        r = conn.execute("SELECT * FROM memories WHERE id='scene_a'").fetchone()
        assert r["body"].startswith(before.rstrip()) and "## 纠正（" in r["body"] and r["quiet"] == 0
        assert "scene_a" in allowed(conn, Filters(favorite=True))
    assert call(tools, "memory_stats", {"view": "favorites"})["items"][0]["id"] == "scene:scene_a"
    read = call(tools, "read", {"bucket_id": "scene_a"})
    assert "十月" in str(read)
    with pytest.raises(BadRequest):
        call(tools, "edit_memory", {"id": "scene_a", "reason": "x", "favorite": "yes"})


def test_self_entry_cannot_take_flags(tmp_path):
    tools = make(tmp_path)
    with store.reading(tools.path) as conn:
        pinned = conn.execute("SELECT id FROM memories WHERE pinned=1").fetchone()
    if pinned:
        with pytest.raises(Conflict):
            call(tools, "edit_memory", {"id": pinned[0], "reason": "x", "favorite": True})


def test_write_mentions_earlier_related_memory(tmp_path):
    tools = make(tmp_path)
    out = call(tools, "write", {"content": "又下雨了，没带伞，打雷", "tags": ["下雨"], "date": "2027-01-05",
                                "decision": "new"}, idempotency_key="k-earlier")
    assert out["status"] == "saved"
    assert [e["ref"] for e in out.get("earlier", [])] == ["scene:scene_a"] and out["earlier_note"]
    again = call(tools, "write", {"content": "又下雨了，没带伞，打雷", "tags": ["下雨"], "date": "2027-01-05",
                                  "decision": "new"}, idempotency_key="k-earlier")
    assert again == out                                  # 重试拿回执，结果一样


def test_memory_page_flags_and_carry(tmp_path):
    c, db = client(tmp_path)
    with c:
        r = c.post("/memory/api/memories/s_rain/flags", json={"favorite": True, "doubt": "不是这天"}, headers=HOME)
        assert r.status_code == 200 and set(r.json()["changed"]) == {"favorite"}      # 11-22 只留收藏
        page = c.get("/memory/m/s_rain", headers=AUTH).text
        assert "取消收藏" in page and "这条不准" not in page and "别主动想起" not in page
        assert "s_rain" in str(c.get("/memory/api/memories?fav=1", headers=AUTH).json())
        assert c.post("/memory/api/memories/s_rain/flags", json={"favorite": True}, headers=HOME).status_code == 400
        r = c.post("/memory/api/carry", json={"action": "add", "kind": "concern", "text": "她面试结果"}, headers=HOME)
        assert r.status_code == 200
        key = r.json()["item"]["id"]
        page = c.get("/memory/carry", headers=AUTH).text
        assert "她面试结果" in page and "你加的" in page
        assert c.post("/memory/api/carry", json={"action": "close", "id": key}, headers=HOME).status_code == 200
        assert c.post("/memory/api/carry", json={"action": "list"}, headers=HOME).status_code == 400
