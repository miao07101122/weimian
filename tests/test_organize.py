"""自动整理 Event（organize.py）：切段、给模型的提示、检查模型输出、写库、重跑不重复。不联网、不花钱。"""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from weimian_memory import organize as org
from weimian_memory import store
from weimian_memory.llm import FakeLLM, LLMError

BJ = timezone(timedelta(hours=8))
NAMES = {"ai_name": "阿澈", "user_name": "小满"}
MAIN = "ayu-home-main"


def ts(day, hm):
    return datetime.fromisoformat(f"2026-10-{day}T{hm}:00+08:00").timestamp()


def setup(tmp_path, rows):
    path = tmp_path / "m.sqlite3"
    store.init(path)
    with store.transaction(path) as conn:
        for i, (session, role, text, t, extra) in enumerate(rows, 1):
            conn.execute("INSERT INTO raw_messages (id, session, role, text, at, ts, source, message_id, extra) "
                         "VALUES (?,?,?,?,?,?,?,?,?)", (i, session, role, text,
                                                        datetime.fromtimestamp(t, timezone.utc).isoformat(), t,
                                                        "legacy_chat", f"m{i}", json.dumps(extra)))
    return path


def chat(day="30", start="20:00", n=6, session=MAIN, gap=1):
    t0 = ts(day, start)
    return [(session, "user" if i % 2 == 0 else "assistant", f"第{i}句关于下雨天去买伞的事情说得比较长一点", t0 + i * gap * 60, {})
            for i in range(n)]


def go(coro):
    return asyncio.run(coro)


def reply(*events):
    return json.dumps({"events": list(events)}, ensure_ascii=False)


NEW = {"action": "new", "title": "下雨买伞", "body": "她说下雨了，我陪她想买哪把伞。", "evidence": [1, 2, 3], "importance": 4}


# ---------- 切段、读原话 ----------

def test_segments_split_on_30_minute_gaps_and_sessions():
    rows = chat(n=4) + chat(start="20:40", n=2) + chat(start="20:01", n=2, session="other")
    msgs = [org.Message(i, r[1], r[2], "", r[3], r[0], "") for i, r in enumerate(rows, 1)]
    segs = org.segments(msgs)
    assert [(s.session, len(s.messages)) for s in segs] == [(MAIN, 4), ("other", 2), (MAIN, 2)]
    long = [org.Message(i, "user", "字" * 100, "", ts("30", "20:00") + i * 60 + (540 if i >= 7 else 0), MAIN, "")
            for i in range(10)]
    parts = org.segments(long, limit=500)
    assert all(p.chars <= 500 for p in parts) and sum(len(p.messages) for p in parts) == 10
    assert any(p.messages[-1].id == 6 for p in parts)              # 先在最大的停顿（第 7 句前 10 分钟）处切


def test_load_skips_superseded_other_sessions_and_window(tmp_path):
    rows = chat(n=3) + [(MAIN, "assistant", "被重roll替换的回复", ts("30", "20:05"), {"superseded": True}),
                        ("ayu-home-autonomy", "user", "（阿澈自主唤醒）", ts("30", "20:06"), {}),
                        (MAIN, "user", "第二天", ts("31", "09:00"), {})]
    path = setup(tmp_path, rows)
    with store.reading(path) as conn:
        got = org.load(conn, [MAIN], ts("30", "00:00"), ts("31", "00:00"))
    assert [m.text[:3] for m in got] == ["第0句", "第1句", "第2句"]


# ---------- 提示和检查 ----------

def test_prompt_numbers_messages_names_and_hides_attachment_urls():
    msgs = [org.Message(1, "user", "看[附件:a.png](/api/attachments/abc?name=a.png)", "", ts("30", "20:00"), MAIN, ""),
            org.Message(2, "assistant", "好看", "", ts("30", "20:01"), MAIN, "")]
    text = org.prompt(org.Segment(MAIN, msgs), [], NAMES)
    assert "[1] 10-30 20:00 小满：看[附件:a.png]" in text and "[2] 10-30 20:01 阿澈：好看" in text
    assert "/api/attachments" not in text and "无" in text
    rules = org.RULES.format(**NAMES)
    assert "我是阿澈，小满是她" in rules and "{ai_name}" not in rules and '{"events": []}' in rules


def test_validate_rejects_bad_output():
    seg = org.Segment(MAIN, [org.Message(i, "user", "这句话说的是下雨天要不要去买一把新伞的事", "", float(i), MAIN, "") for i in range(1, 4)])
    cands = [{"key": "E1", "id": "event_old", "title": "旧事", "remaining": 50}]
    ok = org.validate(org.parse("好的：\n" + reply({**NEW, "evidence": [1, 2]}, {"action": "continue", "target": "E1", "body": "后来呢",
                                                         "evidence": [3, 3]}) + "\n完"), seg, cands)
    assert ok[0]["importance"] == 4 and ok[1]["evidence"] == [3]
    bad = [({**NEW, "evidence": [4]}, "消息编号"), ({**NEW, "evidence": []}, "至少一个"), ({**NEW, "body": " "}, "空"),
           ({**NEW, "title": ""}, "标题"), ({**NEW, "title": "长" * 41}, "标题"), ({**NEW, "body": "长" * 1501}, "超过"),
           ({**NEW, "action": "rewrite"}, "action"), ({"action": "continue", "target": "E9", "body": "x", "evidence": [1]}, "不在"),
           ({"action": "continue", "target": "E1", "body": "长" * 1501, "evidence": [1]}, "超过")]
    for event, why in bad:
        with pytest.raises(org.Invalid, match=why):
            org.validate(org.parse(reply(event)), seg, cands)
    with pytest.raises(org.Invalid, match="两次"):
        twice = {"action": "continue", "target": "E1", "body": "x", "evidence": [1]}
        org.validate(org.parse(reply(twice, {**twice, "evidence": [2]})), seg, cands)
    with pytest.raises(org.Invalid, match="JSON"):
        org.parse('{"events": [')
    full = org.validate(org.parse(reply({"action": "continue", "target": "E1", "body": "长" * 51, "evidence": [1, 2, 3]})), seg, cands)
    assert full[0]["action"] == "new" and full[0]["title"] == "旧事（后续）" and full[0]["follows"] == "event_old"  # 写满了：另起一条接着写
    assert org.validate(org.parse(reply({**NEW, "importance": 99})), seg, cands)[0]["importance"] == 10
    assert org.validate(org.parse(reply({**NEW, "importance": "高"})), seg, cands)[0]["importance"] == 3


# ---------- 整理、写库、重跑 ----------

def run(path, llm, **kw):
    return go(org.run(path, llm, [MAIN], since=ts("30", "00:00"), now=ts("31", "12:00"), names=NAMES, **kw))


def test_new_draft_written_with_evidence_and_rerun_is_noop(tmp_path):
    """11-22 起整理写的是「待处理」的记忆稿，不直接存成记忆。"""
    path = setup(tmp_path, chat())
    llm = FakeLLM(reply(NEW))
    got = run(path, llm)
    assert got["done"] == 1 and len(got["events"]) == 1 and "小满" in llm.calls[0]["user"]
    with store.reading(path) as conn:
        d = conn.execute("SELECT * FROM drafts WHERE id=?", (got["events"][0],)).fetchone()
        seg = conn.execute("SELECT status, events, attempts FROM organize_segments").fetchone()
        assert (d["status"], d["date"], d["origin"], d["segment"]) == ("pending", "2026-10-30", "organize", f"{MAIN}:6")
        assert json.loads(d["raw_ids"]) == [1, 2, 3] and json.loads(d["extra"])["importance"] == 4
        assert d["started_at"] < d["ended_at"]
        assert conn.execute("SELECT count(*) FROM memories").fetchone()[0] == 0       # 还没存进正式记忆
        assert seg["status"] == "done" and json.loads(seg["events"]) == [d["id"]] and seg["attempts"] == 1
    again = FakeLLM()
    assert run(path, again)["segments"] == 1 and again.calls == []   # 再跑：段还在，但不再调模型、不重复写
    with store.reading(path) as conn:
        assert conn.execute("SELECT count(*) FROM drafts").fetchone()[0] == 1


def test_open_segment_and_until_wait(tmp_path):
    path = setup(tmp_path, chat())
    open_now = go(org.run(path, FakeLLM(), [MAIN], since=0, now=ts("30", "20:20"), names=NAMES))
    assert open_now["segments"] == 0                                 # 最后一句才 15 分钟前，可能还在聊
    capped = go(org.run(path, FakeLLM(), [MAIN], since=0, until=ts("30", "20:01"), now=ts("31", "12:00")))
    assert capped["segments"] == 0                                   # 段结束得比 until 晚，留给下一窗


def test_short_segment_skipped_without_model(tmp_path):
    path = setup(tmp_path, [(MAIN, "user", "晚安", ts("30", "23:00"), {}), (MAIN, "assistant", "晚安", ts("30", "23:01"), {})])
    llm = FakeLLM()
    assert run(path, llm)["skipped"] == 1 and llm.calls == []


def test_bad_output_retried_once_with_error_then_failed_and_retried_next_run(tmp_path):
    path = setup(tmp_path, chat())
    llm = FakeLLM("不是JSON", reply({**NEW, "evidence": [99]}))
    assert run(path, llm)["failed"] == 1
    assert "上一次的输出不合格" in llm.calls[1]["user"] and "没有找到 JSON" in llm.calls[1]["user"]
    with store.reading(path) as conn:
        assert conn.execute("SELECT status, attempts FROM organize_segments").fetchone()[:] == ("failed", 1)
    assert run(path, FakeLLM(reply(NEW)))["done"] == 1             # 下次运行再试
    with store.transaction(path) as conn:
        conn.execute("UPDATE organize_segments SET status='failed', attempts=3")
    assert run(path, FakeLLM()).get("given_up") == 1                 # 3 次都不行就不再自动试


def test_model_error_marks_failed_without_retry(tmp_path):
    path = setup(tmp_path, chat())
    llm = FakeLLM(LLMError("uu6 返回 502"))
    assert run(path, llm)["failed"] == 1 and len(llm.calls) == 1


def test_empty_events_means_done_with_nothing(tmp_path):
    path = setup(tmp_path, chat())
    got = run(path, FakeLLM(reply()))
    assert got["done"] == 1 and got["events"] == []


def test_continue_appends_to_pending_draft(tmp_path):
    path = setup(tmp_path, chat(day="30", start="20:00") + chat(day="30", start="22:00"))
    first = FakeLLM(reply(NEW), lambda s, u: reply({"action": "continue", "target": "E1", "body": "晚些时候她又说买到了。",
                                                     "evidence": [2]}) if "[E1] 下雨买伞" in u else "错")
    got = run(path, first)
    assert got["done"] == 2 and got["events"][0] == got["events"][1]
    with store.reading(path) as conn:
        d = conn.execute("SELECT body, revision, raw_ids, ended_at FROM drafts").fetchone()
        assert d["body"].endswith("\n\n晚些时候她又说买到了。") and d["revision"] == 2
        assert len(json.loads(d["raw_ids"])) == 4
    with store.transaction(path) as conn:                            # 他处理过的稿不再续
        conn.execute("UPDATE drafts SET status='rejected'")
        conn.execute("DELETE FROM organize_segments")
    llm = FakeLLM(reply(), reply())
    run(path, llm)
    assert all("[E1]" not in c["user"] for c in llm.calls)


def test_goodnight_only_event_is_dropped_not_failed():
    msgs = [org.Message(1, "user", "晚安啦", "", 1.0, MAIN, ""), org.Message(2, "assistant", "晚安，早八别迟到。", "", 2.0, MAIN, ""),
            org.Message(3, "user", "今天把六级阅读做了两篇，第二篇错了四道，感觉长难句还是看不懂", "", 3.0, MAIN, ""),
            org.Message(4, "assistant", "错四道不算崩，长难句先拆主干，明天我陪你拆两句", "", 4.0, MAIN, "")]
    got = org.validate(org.parse(reply({**NEW, "title": "晚安", "evidence": [1, 2]}, {**NEW, "title": "六级阅读", "evidence": [3, 4]})),
                       org.Segment(MAIN, msgs), [])
    assert [e["title"] for e in got] == ["六级阅读"]


def test_unverified_quotes_lose_brackets_and_unknown_numbers_are_flagged():
    from weimian_memory import organize
    """「」里对不上原话的去掉引号（忽略标点空格）；正文里原话没有的两位以上数字先打回一次。"""
    seg = organize.Segment("main", [
        organize.Message(1, "user", "而你就是团团，我不心疼团团啊我也吃团团，饺子不是涨价是平台券变小了，杀熟的老套路了", "", 1794000000.0, "main", "a"),
        organize.Message(2, "assistant", "饺子 5.5，上周四块多。", "", 1794000060.0, "main", "b")])
    said = organize._loose("\n".join(m.text for m in seg.messages))
    assert organize.unquote_unverified("她说「而你就是团团」，又说「而你就是汤圆」。「饺子5.5」", said) == \
        "她说「而你就是团团」，又说而你就是汤圆。「饺子5.5」"
    assert organize.unknown_numbers("饺子 5.5，等了 30 分钟，一共 3 次", seg) == ["30"]
    data = {"events": [{"action": "new", "title": "饺子", "body": "饺子 5.5，她等了 30 分钟。",
                        "evidence": [1, 2], "importance": 2}]}
    try:
        organize.validate(data, seg, [], strict=True)
        assert False, "应该打回"
    except organize.Invalid as exc:
        assert "30" in str(exc)
    assert [e["title"] for e in organize.validate(data, seg, [], strict=False)] == ["饺子"]


def test_shared_evidence_bounced_then_given_to_first_event():
    """11-22：同一批消息被拆进两条（一件事拆好几条）先打回；重试那次重复的消息归先出现的那条。"""
    seg = org.Segment(MAIN, [org.Message(i, "user", f"第{i}句说的是下雨天要不要去买一把新伞的事，伞骨要结实一点，颜色要浅一点，最好能折起来放包里", "", float(i), MAIN, "")
                             for i in range(1, 5)])
    data = {"events": [{**NEW, "evidence": [1, 2, 3]}, {**NEW, "title": "又是伞", "evidence": [3, 4]},
                       {**NEW, "title": "全是重复", "evidence": [1, 2]}]}
    with pytest.raises(org.Invalid, match="消息 3"):
        org.validate(data, seg, [], strict=True)
    got = org.validate(data, seg, [], strict=False)
    assert [(e["title"], e["evidence"]) for e in got] == [("下雨买伞", [1, 2, 3]), ("又是伞", [4])]


def test_quotes_and_numbers_checked_against_own_evidence_only():
    """「同步失败」和「导出按钮」两件事，正文只能用自己 evidence 里的原话和数字。"""
    seg = org.Segment(MAIN, [
        org.Message(1, "user", "之前那个记账小程序因为导出按钮的问题修了不下十次，始终没修好，我都烦死了真的，以后再也不想碰它了", "", 1794000000.0, MAIN, "a"),
        org.Message(2, "user", "这个是同步失败，上个月花了两小时排查，最后发现是自己在路径后面多写了个斜杠，白折腾一晚上", "", 1794000060.0, MAIN, "b")])
    mixed = {"action": "new", "title": "导出按钮", "body": "她说「这个是同步失败」，导出修了 10 次。", "evidence": [1], "importance": 3}
    got = org.validate({"events": [mixed]}, seg, [], strict=False)
    assert "「" not in got[0]["body"]            # 别的话题的原话不能挂引号冒充这件事的原话
    with pytest.raises(org.Invalid, match="10"):
        org.validate({"events": [{**mixed, "body": "导出修了 10 次。"}]}, seg, [], strict=True)
    ok = {**mixed, "title": "同步失败", "body": "她说「这个是同步失败」，花了两小时排查。", "evidence": [2]}
    assert "「这个是同步失败」" in org.validate({"events": [ok]}, seg, [], strict=True)[0]["body"]


def test_follow_up_title_does_not_stack():
    seg = org.Segment(MAIN, [org.Message(i, "user", "这句话说的是下雨天要不要去买一把新伞的事", "", float(i), MAIN, "") for i in range(1, 4)])
    cands = [{"key": "E1", "id": "event_old", "title": "聊生孩子（后续）", "remaining": 10}]
    got = org.validate({"events": [{"action": "continue", "target": "E1", "body": "长" * 50, "evidence": [1, 2, 3]}]}, seg, cands)
    assert got[0]["title"] == "聊生孩子（后续）"


def test_long_candidate_shows_its_ending():
    seg = org.Segment(MAIN, [org.Message(1, "user", "接着说", "", ts("30", "20:00"), MAIN, "")])
    body = "开头" + "中" * 1000 + "最后写到这里"
    text = org.prompt(seg, [{"key": "E1", "title": "旧事", "body": body, "date": "10-30", "remaining": 300}], NAMES)
    assert "开头" in text and "最后写到这里" in text and "中间省略" in text


def test_similar_old_event_only_within_recent_hours():
    assert org.SIMILAR_HOURS <= org.RECENT_HOURS     # 隔夜「像」的旧 Event 不给续接（晚上一段聊天和隔天早上不相关的话题曾被并成一条）


# ---------- 11-22：隔了 2 小时以上、话题又不同，不准续接 ----------

def _phone_case(gap_hours):
    """「熬到三点没抢到手机」：11:06 聊完没抢到、劝睡觉；隔了 4.4 小时她发「今晚八点凑单4000」，模型续接到旧那条。"""
    t0 = datetime.fromisoformat("2026-10-15T11:06:57+08:00").timestamp()
    old = {"key": "E1", "id": "event_phone", "title": "熬到三点没抢到手机", "remaining": 1000, "date": "10-15", "ended": t0,
           "body": "她说「我等到三点也没抢到」。我让她中午趴桌上睡一会儿，「你的觉比手机重要」。睡醒了还是不想买就真不买。"}
    msgs = [org.Message(1, "user", "今晚八点凑单4000", "", t0 + gap_hours * 3600, MAIN, "a"),
            org.Message(2, "user", "再买不到我再也不信双十一了", "", t0 + gap_hours * 3600 + 20, MAIN, "b"),
            org.Message(3, "assistant", "4000！比昨晚4199还低了200，这个价要是能凑到就真的别犹豫了。今晚八点我陪你盯着。", "",
                        t0 + gap_hours * 3600 + 40, MAIN, "c")]
    seg = org.Segment(MAIN, msgs)
    data = {"events": [{"action": "continue", "target": "E1", "evidence": [1, 2, 3],
                        "body": "下午她又说「今晚八点凑单4000」，再买不到就再也不信双十一了。我说比昨晚4199还低了200，能凑到就别犹豫。"}]}
    return seg, [old], data


def test_continue_after_long_gap_and_new_topic_is_refused_then_written_as_new():
    seg, cands, data = _phone_case(4.4)
    with pytest.raises(org.Invalid, match="不能续接"):
        org.validate(data, seg, cands, strict=True)
    plan = org.validate(data, seg, cands, strict=False)          # 重试那次不再卡整段：程序改成新写一条
    assert plan[0]["action"] == "new" and plan[0]["title"] and "target" not in plan[0]


def test_continue_within_two_hours_still_allowed():
    seg, cands, data = _phone_case(1.0)
    plan = org.validate(data, seg, cands, strict=True)
    assert plan[0]["action"] == "continue" and plan[0]["target"] == "E1"


def test_continue_after_long_gap_same_topic_allowed():
    seg, cands, data = _phone_case(4.4)
    cands[0]["body"] = "今晚八点凑单4000，再买不到就再也不信双十一了。比昨晚4199还低了200，这个价要是能凑到就别犹豫，我陪你盯着。"
    assert org.validate(data, seg, cands, strict=True)[0]["action"] == "continue"


def test_candidates_carry_end_time_for_the_check(tmp_path):
    assert org.continuable({"title": "x", "body": "y"}, org.Segment(MAIN, []), "") is True   # 没有 ended 不拦
