"""整理出稿硬检查（12-02 t5e）：禁写词、超 300 字、逐项列清单/照抄长回复。第一次不过带原因退回重写一次；
重写后还不过不丢，带着原因进待处理，由阿澈在 review_memory_drafts 裁决。不联网、不花钱。"""
import json

import pytest

from weimian_memory import drafts, hard_check, store
from weimian_memory import organize as org
from weimian_memory.fields import BadRequest
from weimian_memory.llm import FakeLLM
from tests.test_organize import MAIN, NEW, chat, reply, run, setup, ts
from tests.tool_helpers import call, make

BANNED = {**NEW, "body": "她说下雨了，我说要带伞，被她纠正了，我认了。"}
LONG = {**NEW, "body": "她说下雨了，我陪她想买哪把伞。" * 25}          # 375 字


# ---------- 判据 ----------

def test_banned_words_and_variants():
    for body in ["我说周二，被她纠正了。", "她立刻纠正我是周三。", "我记成了周二。", "我又记错了日子。", "这口锅我认了。",
                 "我认了这口锅。", "我以为是周二，结果是周三。", "我收回刚才那句。", "我马上改口。"]:
        got = hard_check.problems(body)
        assert got and "禁写词" in got[0], body
    assert hard_check.problems("她说是周三，我们约好周三去。") == []
    assert hard_check.problems("她学我说话「我认了」，笑了半天。") == []      # 引号里是原话，不算


def test_length_limit():
    assert hard_check.problems("好" * 300) == []
    assert "301 字" in hard_check.problems("好" * 301)[0]


def test_listing_detected():
    for body in ["她问吃什么。\n1. 包子\n2. 豆浆", "我推荐了①包子②豆浆。", "她早上吃了包子、豆浆、鸡蛋、苹果、香蕉。",
                 "首先，做阅读。其次，做翻译。最后，写作文。", "阅读先做；翻译后做；作文最后；听力不做。"]:
        got = hard_check.problems(body)
        assert got and "逐项列" in got[0], body
    assert hard_check.problems("她买了包子和豆浆，然后，又说不饿了，最后，全给了我。") == []


def test_copied_long_reply_detected_only_for_my_long_replies():
    tip = ("下雨天出门记得带一把大一点的伞，鞋子换成防水的，裤脚挽起来，路上慢慢走，到了地方先把湿衣服换掉，"
           "再喝点热水暖暖身子，晚上早点睡别着凉了，明天要是还下雨就打车去，不要硬撑着骑车，路滑容易摔。") * 2
    body = "她说下雨，我叮嘱她" + tip[:30] + "。"
    assert "照抄" in hard_check.problems(body, [("assistant", tip)])[0]
    assert hard_check.problems(body, [("user", tip)]) == []                    # 她的话不算我的长回复
    assert hard_check.problems(body, [("assistant", tip[:40])]) == []          # 短回复不算
    assert hard_check.problems("她说下雨，我让她带伞。", [("assistant", tip)]) == []


# ---------- 整理：只退回违规稿重写、二次违规进队列、不死循环（t5h） ----------

def rw(*bodies, keys=None):
    keys = keys or [f"R{i}" for i in range(1, len(bodies) + 1)]
    return json.dumps({"rewrites": [{"key": k, "body": b} for k, b in zip(keys, bodies)]}, ensure_ascii=False)


CLEAN = {**NEW, "title": "约好挑伞", "body": "她说下雨了，我们约好周末一起去挑伞。", "evidence": [1, 2]}
BAD1 = {**BANNED, "title": "认错", "evidence": [3, 4]}
BAD2 = {**LONG, "title": "长稿", "evidence": [5, 6]}


def _drafts(path):
    with store.reading(path) as conn:
        return [dict(r) for r in conn.execute("SELECT body, extra, status FROM drafts").fetchall()]


def test_violation_bounced_with_reasons_then_clean_retry_saved(tmp_path):
    path = setup(tmp_path, chat())
    llm = FakeLLM(reply(BANNED), rw(NEW["body"]))
    got = run(path, llm)
    assert got["done"] == 1 and len(llm.calls) == 2
    again = llm.calls[1]["user"]
    assert "[R1]" in again and "硬检查没过" in again and "「被她纠正了」" in again and "「我认了」" in again
    assert "上一次的输出不合格" not in again                            # 不再整批退回
    d = _drafts(path)[0]
    assert d["status"] == "pending" and d["body"] == NEW["body"] and "hard_check" not in json.loads(d["extra"])


def test_clean_batch_never_resent(tmp_path):
    path = setup(tmp_path, chat())
    llm = FakeLLM(reply(CLEAN, {**NEW, "title": "另一件", "body": "她说下雨了，我们说好打车。", "evidence": [3, 4]}))
    got = run(path, llm)
    assert got["done"] == 1 and len(got["events"]) == 2 and len(llm.calls) == 1


def test_mixed_batch_only_bad_drafts_rewritten(tmp_path):
    path = setup(tmp_path, chat())
    llm = FakeLLM(reply(CLEAN, BAD1, BAD2), rw("她说下雨了，我们说好带伞。", "她说下雨了，我陪她挑了把大伞。"))
    got = run(path, llm)
    assert got["done"] == 1 and len(got["events"]) == 3 and len(llm.calls) == 2
    again = llm.calls[1]["user"]
    assert "[R1]" in again and "[R2]" in again and "[R3]" not in again
    assert CLEAN["body"] not in again and CLEAN["title"] not in again          # 干净稿模型碰不到
    assert "一共 2 份" in again
    bodies = {d["body"]: d for d in _drafts(path)}
    assert set(bodies) == {CLEAN["body"], "她说下雨了，我们说好带伞。", "她说下雨了，我陪她挑了把大伞。"}
    assert all("hard_check" not in json.loads(d["extra"]) for d in bodies.values())


def test_rewrite_count_conserved_fewer_is_violation(tmp_path):
    path = setup(tmp_path, chat())
    llm = FakeLLM(reply(CLEAN, BAD1, BAD2), rw("她说下雨了，我们说好带伞。"))      # 送 2 份只交回 1 份
    got = run(path, llm)
    assert got["done"] == 1 and len(got["events"]) == 3 and len(llm.calls) == 2
    bodies = {d["body"]: json.loads(d["extra"]).get("hard_check") for d in _drafts(path)}
    assert bodies[CLEAN["body"]] is None and bodies["她说下雨了，我们说好带伞。"] is None
    flags = bodies[LONG["body"]]                                                # 没交回那份保留原稿、带标记进待处理
    assert "375 字" in flags[0] and "份数变少" in flags[-1] and "送去 2 份只交回 1 份" in flags[-1]


def test_rewrite_without_keys_and_wrong_count_all_flagged(tmp_path):
    path = setup(tmp_path, chat())
    llm = FakeLLM(reply(CLEAN, BAD1, BAD2), reply({**NEW, "body": "她说下雨了，我们说好带伞。"}))   # 没 key 还少交
    run(path, llm)
    bodies = {d["body"]: json.loads(d["extra"]).get("hard_check") for d in _drafts(path)}
    assert bodies[CLEAN["body"]] is None
    assert "份数变少" in bodies[BANNED["body"]][-1] and "份数变少" in bodies[LONG["body"]][-1]


def test_rewrite_one_in_two_out_is_violation(tmp_path):
    path = setup(tmp_path, chat())
    llm = FakeLLM(reply(BAD1), rw("她说下雨了。", "她说要带伞。", keys=["R1", "R1"]))
    run(path, llm)
    flags = json.loads(_drafts(path)[0]["extra"])["hard_check"]
    assert len(_drafts(path)) == 1 and "交回了 2 份" in flags[-1]


def test_rewrite_call_failure_keeps_original_flagged(tmp_path):
    path = setup(tmp_path, chat())
    llm = FakeLLM(reply(CLEAN, BAD1), RuntimeError("网关超时"))
    got = run(path, llm)
    assert got["done"] == 1 and len(got["events"]) == 2
    bodies = {d["body"]: json.loads(d["extra"]).get("hard_check") for d in _drafts(path)}
    assert bodies[CLEAN["body"]] is None and "重写调用失败" in bodies[BANNED["body"]][-1]


def test_second_violation_goes_to_queue_with_reasons_not_dropped(tmp_path):
    path = setup(tmp_path, chat())
    llm = FakeLLM(reply(BANNED), rw(LONG["body"]))
    got = run(path, llm)
    assert got["done"] == 1 and len(got["events"]) == 1 and len(llm.calls) == 2
    with store.reading(path) as conn:
        d = conn.execute("SELECT * FROM drafts").fetchone()
        seg = conn.execute("SELECT status, attempts FROM organize_segments").fetchone()
    assert d["status"] == "pending" and d["body"] == LONG["body"] and d["id"] == got["events"][0]
    flags = json.loads(d["extra"])["hard_check"]
    assert len(flags) == 1 and "375 字" in flags[0]
    assert seg[:] == ("done", 1)
    again = FakeLLM()
    run(path, again)
    assert again.calls == []                                           # 段已完成，不再调模型


def test_retry_capped_at_once_no_endless_loop(tmp_path):
    path = setup(tmp_path, chat())
    llm = FakeLLM(*[reply(BANNED)] * 5)
    got = run(path, llm)
    assert got["done"] == 1 and len(llm.calls) == 2 and len(llm.replies) == 3   # 只重试 1 次
    with store.reading(path) as conn:
        flags = json.loads(conn.execute("SELECT extra FROM drafts").fetchone()[0])["hard_check"]
    assert "禁写词" in flags[0]


def test_validate_marks_without_bouncing_whole_batch():
    seg = org.Segment(MAIN, [org.Message(i, "user" if i % 2 else "assistant", "第几句关于下雨天去买伞的事情说得比较长一点",
                                         "", ts("30", "20:00") + i * 60, MAIN, f"m{i}") for i in range(1, 5)])
    data = {"events": [{**NEW, "evidence": [1, 2]}, {**BANNED, "title": "认错", "evidence": [3, 4]}]}   # 各绑够 40 字原话
    for strict in (True, False):          # t5h：硬检查不再让整批不合格，只给违规那份打标记
        got = org.validate(data, seg, [], strict=strict)
        assert "hard_check" not in got[0] and "禁写词" in got[1]["hard_check"][0]


def test_continue_with_violation_marks_the_pending_draft(tmp_path):
    path = setup(tmp_path, chat())
    with store.transaction(path) as conn:
        did = drafts.insert(conn, title="下雨买伞", body="她说下雨了。", date="2026-10-30", raw_ids=[1],
                            extra={"hard_check": ["旧的原因"]})
    with store.reading(path) as conn:
        seg = org.segments(org.load(conn, [MAIN], 0, ts("31", "12:00")))[0]
    plan = [{"action": "continue", "target": "E1", "body": "我认了。", "evidence": [2], "threads": [],
             "hard_check": ["新的原因"]}]
    org.write(path, seg, plan, [{"key": "E1", "id": did}], model="fake", attempts=1)
    with store.reading(path) as conn:
        d = conn.execute("SELECT body, extra FROM drafts WHERE id=?", (did,)).fetchone()
    assert d["body"].endswith("我认了。") and json.loads(d["extra"])["hard_check"] == ["旧的原因", "新的原因"]


# ---------- 阿澈视角：看得到原因，自己按规则重写才存得进，或者拒绝 ----------

def _flagged(tools, body="她说下雨了，被她纠正了。"):
    did = call(tools, "review_memory_drafts", {"action": "list"})["items"][0]["draft_id"]
    with store.transaction(tools.path) as conn:
        conn.execute("UPDATE drafts SET body=?, extra=json_set(extra, '$.hard_check', json(?)) WHERE id=?",
                     (body, json.dumps(["正文有禁写词「被她纠正了」：纠正后直接写对的说法"], ensure_ascii=False), drafts.bare(did)))
    return did


def test_reviewer_sees_reasons_and_must_rewrite_by_rules(tmp_path):
    tools = make(tmp_path)
    did = _flagged(tools)
    listed = call(tools, "review_memory_drafts", {"action": "list"})
    item = listed["items"][0]
    assert "被她纠正了" in item["hard_check_failed"][0]
    assert "rewrite" in item["hard_check_note"] and "reject" in item["hard_check_note"]
    assert "hard_check_failed" in listed["note"]
    got = call(tools, "review_memory_drafts", {"action": "read", "draft_id": did})
    assert got["hard_check_failed"] and got["body"] == "她说下雨了，被她纠正了。"
    base = {"draft_id": did, "moods": ["安心"], "feeling": "我在。", "decision": "new", "reason": "按原话改掉认错那句"}
    with pytest.raises(BadRequest, match="被她纠正"):
        call(tools, "review_memory_drafts", {**base, "action": "accept"})              # 照原稿存不收
    with pytest.raises(BadRequest, match="我认了"):
        call(tools, "review_memory_drafts", {**base, "action": "rewrite", "title": "她说下雨",
                                             "body": "她说下雨了，我认了。", "cues": "下雨", "evidence": [7]})
    done = call(tools, "review_memory_drafts", {**base, "action": "rewrite", "title": "她说下雨",
                                                "body": "她说「下雨了」。", "cues": "下雨", "evidence": [7]})
    assert done["draft_status"] == "rewritten"


def test_reviewer_can_reject_flagged_draft(tmp_path):
    tools = make(tmp_path)
    did = _flagged(tools)
    out = call(tools, "review_memory_drafts", {"action": "reject", "draft_id": did, "reason": "只是认错的来回，没有记忆价值"})
    assert out["status"] == "rejected"
    item = call(tools, "review_memory_drafts", {"action": "list", "status": "rejected"})["items"][0]
    assert item["reason"].startswith("只是认错")


def test_unflagged_drafts_not_rechecked(tmp_path):
    """没标记的稿（硬检查上线前的、或者过了的）存稿规则照旧。"""
    tools = make(tmp_path)
    did = call(tools, "review_memory_drafts", {"action": "list"})["items"][0]["draft_id"]
    item = call(tools, "review_memory_drafts", {"action": "list"})["items"][0]
    assert "hard_check_failed" not in item
    done = call(tools, "review_memory_drafts", {"action": "accept", "draft_id": did, "moods": ["安心"], "feeling": "我在。",
                                                "decision": "new", "body": "她说下雨了，我认了。"})
    assert done["draft_status"] == "accepted"
