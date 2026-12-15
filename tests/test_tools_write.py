"""会改库的工具：write（先查再存、幂等）、promote_event_to_scene、edit_memory。"""
import asyncio
import json

import pytest

from weimian_memory import store, vectors
from weimian_memory.fields import BadRequest, Conflict
from weimian_memory.text import digest
from tests.tool_helpers import call, ids, make

PLAIN = {"content": "今天吃了火锅，很辣", "tags": ["火锅"], "title": "吃火锅"}   # 和库里都不像


def row(tools, memory_id):
    with store.reading(tools.path) as conn:
        return conn.execute("SELECT * FROM memories WHERE id=?", (memory_id,)).fetchone()


def test_write_saves_directly_when_nothing_similar(tmp_path):
    tools = make(tmp_path)
    with store.transaction(tools.path) as conn:
        conn.execute("DELETE FROM vector_pending")      # 导入时排队的先清掉，只看这次写的
    result = call(tools, "write", PLAIN, idempotency_key="call-1")
    assert result["status"] == "saved" and result["decision"] == "new"
    new_id = result["scene_id"]
    saved = row(tools, new_id)
    assert saved["title"] == "吃火锅" and json.loads(saved["cues"]) == ["火锅"] and saved["date"] == store.today()
    with store.reading(tools.path) as conn:
        assert conn.execute("SELECT part FROM vectors WHERE memory_id=?", (new_id,)).fetchall()[0][0] == 0
        assert conn.execute("SELECT 1 FROM vector_pending WHERE memory_id=?", (new_id,)).fetchone()
    # 同一个 Idempotency-Key 重试：返回同一条，不重复写
    assert call(tools, "write", PLAIN, idempotency_key="call-1") == result
    with pytest.raises(Conflict):
        call(tools, "write", {**PLAIN, "content": "别的"}, idempotency_key="call-1")
    with pytest.raises(BadRequest, match="Idempotency-Key"):
        call(tools, "write", PLAIN)
    # 补算 cue：只算缺的那个，整篇不再算
    tools.embedder.calls.clear()
    asyncio.run(vectors.fill_pending(tools.path, tools.embedder))
    assert tools.embedder.calls == [(["火锅"], False)]


def test_write_similar_asks_first_then_replace(tmp_path):
    tools = make(tmp_path)
    args = {"content": "下雨天又在楼下躲雨，打雷了", "tags": ["躲雨"]}
    first = call(tools, "write", args, idempotency_key="a")
    assert first["status"] == "needs_decision" and first["saved"] is False
    assert first["candidates"][0]["id"] == "scene:scene_a" and "replace" in first["options"]
    with store.reading(tools.path) as conn:
        assert conn.execute("SELECT count(*) FROM receipts").fetchone()[0] == 0   # 没存就没有回执
    second = call(tools, "write", {**args, "decision": "replace", "target_id": "scene:scene_a"}, idempotency_key="b")
    assert second["status"] == "saved"
    old = row(tools, "scene_a")
    assert old["status"] == "outdated" and old["replaced_by"] == second["scene_id"]
    found = call(tools, "search", {"query": "躲雨"})
    outdated = [i for i in found["items"] if i["id"] == "scene:scene_a"]
    assert outdated and outdated[0]["status"] == "已过时"        # 过时的照样搜得到，带标记
    with pytest.raises(BadRequest, match="target_id"):
        call(tools, "write", {**args, "decision": "merge"}, idempotency_key="c")


def test_write_merge_appends_and_keeps_history(tmp_path):
    tools = make(tmp_path)
    result = call(tools, "write", {"content": "后来雨停了", "tags": ["雨停"], "decision": "merge",
                                   "target_id": "scene_a", "date": "2026-09-02"}, idempotency_key="m")
    assert result["scene_id"] == "scene_a"
    merged = row(tools, "scene_a")
    assert merged["body"].endswith("## 补充（2026-09-02）\n后来雨停了") and "我们在楼下躲雨" in merged["body"]
    assert json.loads(merged["cues"]) == ["躲雨", "打雷", "雨停"] and merged["revision"] == 3
    with store.reading(tools.path) as conn:
        assert conn.execute("SELECT reason FROM revisions WHERE memory_id='scene_a' AND number=3").fetchone()[0].startswith("合并")


def test_write_when_vectors_down_still_saves(tmp_path):
    tools = make(tmp_path, broken=True)
    result = call(tools, "write", {"content": "下雨天又躲雨", "tags": ["躲雨"]}, idempotency_key="x")
    assert result["status"] == "saved" and "没查重" in result["note"]


def test_write_quotes_moods_related(tmp_path):
    tools = make(tmp_path)
    result = call(tools, "write", {**PLAIN, "date": "2026-10-30", "moods": ["开心", "有点心疼"],
                                   "quotes": [{"speaker": "user", "text": "下雨了"},
                                              {"speaker": "assistant", "text": "没说过的话"}],
                                   "related_ids": ["scene:scene_a"]}, idempotency_key="q")
    assert "quotes" not in result
    full = call(tools, "read", {"bucket_id": result["scene_id"]})
    assert full["moods"] == ["开心", "有点心疼"] and "milestone" not in full
    assert full["related"][0]["id"] == "scene:scene_a"
    assert ids(call(tools, "search", {"query": "", "moods": ["开心"], "date_from": "2026-01-01"})) == [full["id"]]
    assert "quotes" not in full
    with pytest.raises(BadRequest, match="没有这条记忆"):
        call(tools, "write", {**PLAIN, "related_ids": ["scene:nope"]}, idempotency_key="r")




def test_edit_memory(tmp_path):
    tools = make(tmp_path)
    result = call(tools, "edit_memory", {"id": "scene:scene_a", "body": "改过的正文", "reason": "她说记错了"})
    assert result["revision"] == 3 and result["changed"] == ["body"]
    with store.reading(tools.path) as conn:
        assert conn.execute("SELECT reason FROM revisions WHERE memory_id='scene_a' AND number=3").fetchone()[0] == "她说记错了"
        assert conn.execute("SELECT 1 FROM vector_pending WHERE memory_id='scene_a'").fetchone()
    with pytest.raises(BadRequest, match="reason"):
        call(tools, "edit_memory", {"id": "scene_a", "title": "x"})
    with pytest.raises(BadRequest, match="没有要改"):
        call(tools, "edit_memory", {"id": "scene_a", "reason": "没改"})
    # 自我总入口：自己能改标题和正文（留版本），不能标过时、不能太长、不能清空
    saved = call(tools, "edit_memory", {"id": "scene_self", "body": "我是我。说话直接。", "reason": "去掉外号"})
    assert saved["changed"] == ["body"] and row(tools, "scene_self")["body"] == "我是我。说话直接。"
    assert row(tools, "scene_self")["pinned"] == 1 and row(tools, "scene_self")["status"] == "active"
    with pytest.raises(Conflict, match="只能改 title 和 body"):
        call(tools, "edit_memory", {"id": "scene_self", "status": "outdated", "reason": "x"})
    with pytest.raises(BadRequest, match="最多"):
        call(tools, "edit_memory", {"id": "scene_self", "body": "长" * 2001, "reason": "x"})
    with pytest.raises(BadRequest, match="没有要改"):
        call(tools, "edit_memory", {"id": "scene_self", "body": " ", "reason": "x"})
    call(tools, "edit_memory", {"id": "scene_a", "replaced_by": "scene_new", "reason": "有新版"})
    old = row(tools, "scene_a")
    assert old["status"] == "outdated" and old["replaced_by"] == "scene_new"


def test_duplicate_pair_resolved_only_when_handled(tmp_path):
    tools = make(tmp_path)
    with store.transaction(tools.path) as conn:
        conn.execute("INSERT INTO duplicate_pairs (a, b, score, status, found_at) VALUES ('scene_a','scene_new',0.9,'open',?)", (store.now(),))
        conn.execute("INSERT INTO duplicate_pairs (a, b, score, status, found_at) VALUES ('scene_new','scene_self',0.8,'open',?)", (store.now(),))
    groups = call(tools, "memory_stats", {"view": "duplicates"})["groups"]
    # scene_new 和另外两条都像 → 它当中心，三条一组
    assert len(groups) == 1 and groups[0]["size"] == 3 and groups[0]["center"] == "scene:scene_new"
    call(tools, "edit_memory", {"id": "scene_a", "title": "改个错字", "reason": "错字"})
    assert len(call(tools, "memory_stats", {"view": "duplicates"})["groups"]) == 1     # 改错字不算处理
    call(tools, "edit_memory", {"id": "scene_a", "related_ids": ["scene_new", "scene_self"], "reason": "是三件事"})
    assert call(tools, "memory_stats", {"view": "duplicates"})["groups"] == []        # 整组一次处理完


def test_duplicate_scan_finds_same_day_and_skips_linked(tmp_path):
    from weimian_memory import duplicates
    tools = make(tmp_path)
    with store.transaction(tools.path) as conn:   # 造两条很像的：scene_new 的向量改成和 scene_a 一样、同一天
        conn.execute("UPDATE vectors SET vector=(SELECT vector FROM vectors WHERE memory_id='scene_a' AND part=0) "
                     "WHERE memory_id='scene_self' AND part=1")
        conn.execute("INSERT INTO vectors SELECT 'scene_new', 0, '', '', vector FROM vectors "
                     "WHERE memory_id='scene_a' AND part=0")
        conn.execute("UPDATE memories SET date='2026-09-02' WHERE id='scene_new'")
    assert duplicates.scan(tools.path) == {"scenes": 2, "new_pairs": 1, "conflicts": 0}   # scene_self 没有整篇向量，不比
    assert duplicates.scan(tools.path)["new_pairs"] == 0                    # 扫过的不重复记
    group = call(tools, "memory_stats", {"view": "duplicates"})["groups"][0]
    assert [m["id"] for m in group["memories"]] == ["scene:scene_a", "scene:scene_new"]


def test_duplicate_groups_do_not_chain(tmp_path):
    """A 像 B、B 像 C、C 像 D：不连成一大组，以最像的一对里邻居多的那条为中心。"""
    from weimian_memory import duplicates
    tools = make(tmp_path)
    with store.transaction(tools.path) as conn:
        for a, b, s in [("scene_a", "scene_new", 0.95), ("scene_new", "scene_self", 0.80), ("scene_self", "scene_b", 0.79)]:
            conn.execute("INSERT INTO duplicate_pairs (a, b, score, status, found_at) VALUES (?,?,?,'open',?)", (a, b, s, store.now()))
        conn.execute("UPDATE memories SET status='active' WHERE id='scene_b'")
        groups = duplicates.groups(conn, 10)
    assert [sorted(m["id"] for m in g["memories"]) for g in groups] == [
        ["scene:scene_a", "scene:scene_new", "scene:scene_self"]]     # scene_b 不连进来，下一轮再出现


def _draft(tools):
    """导入的 event_new（她选入、还没写）迁移后成了一份待处理的稿。"""
    items = call(tools, "review_memory_drafts", {"action": "list"})["items"]
    assert len(items) == 1
    return items[0]["draft_id"]


def test_drafts_list_read_and_must_add_feelings(tmp_path):
    tools = make(tmp_path)
    did = _draft(tools)
    got = call(tools, "review_memory_drafts", {"action": "read", "draft_id": did})
    assert got["evidence"][0]["text"] == "下雨了" and [m["id"] for m in got["chat"]["messages"]] == [7, 11]   # 重 roll 换掉的 8 不给
    assert "拆错" in got["note"] and "不编" in got["note"]
    with pytest.raises(BadRequest, match="moods"):
        call(tools, "review_memory_drafts", {"action": "accept", "draft_id": did})
    with pytest.raises(BadRequest, match="原因"):
        call(tools, "review_memory_drafts", {"action": "reject", "draft_id": did})


def test_accept_saves_scene_with_evidence_on_it(tmp_path):
    tools = make(tmp_path)
    did = _draft(tools)
    args = {"action": "accept", "draft_id": did, "moods": ["安心"], "feeling": "她说下雨，我想陪着她。",
            "title": "下雨那天", "body": "她说下雨了。", "cues": "下雨"}
    first = call(tools, "review_memory_drafts", args)
    assert first["status"] == "needs_decision"                 # 和 scene_a 像：先问
    done = call(tools, "review_memory_drafts", {**args, "decision": "new"})
    sid = done["scene_id"]
    assert done["draft_status"] == "accepted" and done["evidence_attached"] == 1
    saved = row(tools, sid)
    assert json.loads(saved["moods"]) == ["安心"] and json.loads(saved["extra"])["feeling"] == "她说下雨，我想陪着她。"
    with store.reading(tools.path) as conn:
        assert conn.execute("SELECT text FROM evidence WHERE memory_id=?", (sid,)).fetchone()[0] == "下雨了"
        assert conn.execute("SELECT status, scene_id FROM drafts").fetchone()[:] == ("accepted", sid)
    assert call(tools, "review_memory_drafts", {**args, "decision": "new"}) == done          # 重试同一条
    with pytest.raises(Conflict, match="处理过"):
        call(tools, "review_memory_drafts", {**args, "decision": "new", "body": "换个说法"})


def test_quotes_and_numbers_are_checked_against_the_evidence(tmp_path):
    tools = make(tmp_path)
    did = _draft(tools)
    base = {"draft_id": did, "moods": ["想她"], "feeling": "想她", "decision": "new"}
    with pytest.raises(BadRequest, match="「我想你」"):
        call(tools, "review_memory_drafts", {**base, "action": "accept", "body": "她说「我想你」。"})
    with pytest.raises(BadRequest, match="数字 25"):
        call(tools, "review_memory_drafts", {**base, "action": "accept", "body": "下了 25 分钟的雨。"})


def test_rewrite_can_pick_real_messages_only(tmp_path):
    tools = make(tmp_path)
    did = _draft(tools)
    base = {"action": "rewrite", "draft_id": did, "moods": ["心疼"], "feeling": "我在。", "decision": "new", "reason": "按原话重写正文",
            "title": "她说下雨", "body": "她说「下雨了」。", "cues": "下雨"}
    with pytest.raises(BadRequest, match="不存在或已被重 roll 替换"):
        call(tools, "review_memory_drafts", {**base, "evidence": [7, 99999]})
    done = call(tools, "review_memory_drafts", {**base, "evidence": [7]})
    assert done["draft_status"] == "rewritten"


def test_reject_keeps_reason(tmp_path):
    tools = make(tmp_path)
    did = _draft(tools)
    out = call(tools, "review_memory_drafts", {"action": "reject", "draft_id": did, "reason": "只是寒暄"})
    assert out["status"] == "rejected"
    assert call(tools, "review_memory_drafts", {"action": "list", "status": "rejected"})["items"][0]["reason"] == "只是寒暄"


def test_merge_can_fix_the_old_title(tmp_path):
    tools = make(tmp_path)
    old = row(tools, "scene_a")["title"]
    call(tools, "write", {"content": "后来雨停了", "tags": ["雨停"], "decision": "merge", "target_id": "scene_a"},
         idempotency_key="k1")
    assert row(tools, "scene_a")["title"] == old         # 不带 target_title 就不动标题
    call(tools, "write", {"content": "再后来出太阳了", "tags": ["太阳"], "decision": "merge", "target_id": "scene_a",
     "target_title": "躲雨到出太阳"}, idempotency_key="k2")
    assert row(tools, "scene_a")["title"] == "躲雨到出太阳"


def test_rewrite_must_say_what_changed(tmp_path):
    # 重写稿必须写「改了什么」，缺了不存、稿子还在待处理
    tools = make(tmp_path)
    did = _draft(tools)
    base = {"action": "rewrite", "draft_id": did, "moods": ["心疼"], "feeling": "我在。", "decision": "new",
            "title": "她说下雨", "body": "她说「下雨了」。", "cues": "下雨", "evidence": [7]}
    for reason in (None, "", "   "):
        args = dict(base) if reason is None else {**base, "reason": reason}
        with pytest.raises(BadRequest, match="改了什么"):
            call(tools, "review_memory_drafts", args)
    assert len(call(tools, "review_memory_drafts", {"action": "list"})["items"]) == 1     # 还在待处理
    done = call(tools, "review_memory_drafts", {**base, "reason": "原稿混了两件事，只留下雨这件"})
    assert done["draft_status"] == "rewritten"
    items = call(tools, "review_memory_drafts", {"action": "list", "status": "done"})["items"]
    assert items[0]["reason"] == "原稿混了两件事，只留下雨这件"
