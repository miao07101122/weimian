"""badscan（不调模型扫有问题的记忆）和 rescan（重新整理，dry-run/备份/outdated/待选）。假数据，不联网、不花钱。"""
import asyncio
import json
import sqlite3
from datetime import datetime, timezone

from weimian_memory import badscan, organize, rescan, store

S = "ayu-home-main"


def t(day, hm):
    return datetime.fromisoformat(f"2026-{day}T{hm}:00+08:00").timestamp()


def db(tmp_path):
    path = tmp_path / "m.sqlite3"
    store.init(path)
    return path


def raw(conn, rid, role, text, ts, session=S):
    conn.execute("INSERT INTO raw_messages (id, session, role, text, at, ts, source, message_id, extra) VALUES (?,?,?,?,?,?,?,?,'{}')",
                 (rid, session, role, text, datetime.fromtimestamp(ts, timezone.utc).isoformat(), ts, "t", f"m{rid}"))


def mem(conn, mid, kind, title, body, date, evidence=(), source_event=None, origin="organize"):
    now = store.now()
    conn.execute("INSERT INTO memories (id, kind, status, title, body, date, revision, origin, source_event_id, extra, created_at, updated_at) "
                 "VALUES (?,?, 'active', ?,?,?,1,?,?,'{}',?,?)", (mid, kind, title, body, date, origin, source_event, now, now))
    for rid in evidence:
        r = conn.execute("SELECT * FROM raw_messages WHERE id=?", (rid,)).fetchone()
        conn.execute("INSERT INTO evidence (id, memory_id, role, text, at, ts, session, message_id, raw_id, active) VALUES (?,?,?,?,?,?,?,?,?,1)",
                     (f"{mid}-{rid}", mid, r["role"], r["text"], r["at"], r["ts"], r["session"], r["message_id"], rid))


def seed(path):
    """两个已知错例：11-11 晚「同步失败」+ 隔天上午笔记软件横评被拼成一条；旧 Scene 写她大二，10-27 她自述大三。"""
    with store.transaction(path) as c:
        raw(c, 1, "user", "我已经大三了", t("10-27", "00:19"))
        raw(c, 10, "user", "那个记账小程序的导出按钮点了没反应，修了好几次都不行", t("11-11", "21:13"))
        raw(c, 11, "assistant", "导出按钮那个bug我记得，上个月你还花两小时排查，最后发现是路径多写了一个斜杠。", t("11-11", "21:14"))
        raw(c, 12, "user", "这个是同步失败", t("11-11", "21:14"))
        raw(c, 13, "user", "我大几了", t("11-11", "21:16"))
        raw(c, 14, "assistant", "大二。资料里是这么记的，去年上的大学。", t("11-11", "21:16"))
        raw(c, 20, "user", "这篇笔记软件横评：结果出乎意料，你给我总结一下呗", t("11-12", "09:47"))
        raw(c, 21, "assistant", "直接全文搜索的那款答对81.4%。", t("11-12", "09:48"))
        mem(c, "event_cc", "event", "记账小程序同步出错",
            "她说记账小程序导出按钮没反应，我把同步失败和导出按钮记混了。她纠正我：「这个是同步失败」。\n\n"
            "她发来笔记软件横评，全文搜索那款答对81.4%，最差的58%。", "2026-11-11", evidence=(10, 11, 12, 13, 14, 20, 21))
        mem(c, "scene_profile", "scene", "板块一小满个人信息备份", "1. 喜欢猫。\n2. 大二，在准备考试。", "2025-09-01",
            origin="legacy-import")
        raw(c, 30, "user", "今天去买伞了，下雨天伞被风吹翻了好几次，最后只能跑回宿舍", t("11-13", "20:00"))
        raw(c, 31, "assistant", "伞翻了就别硬撑，跑回去换衣服，别感冒", t("11-13", "20:01"))
        mem(c, "event_ok", "event", "下雨买伞", "她去买伞，伞被风吹翻了好几次。我让她「跑回去换衣服」。", "2026-11-13", evidence=(30, 31))


def scan(path):
    with store.reading(path) as conn:
        return {f.id: f for f in badscan.scan(conn)}


def test_known_case_cc_and_dehydrate_mixed(tmp_path):
    path = db(tmp_path); seed(path)
    f = scan(path)["event_cc"]
    assert "mixed" in f.codes
    assert len(f.chats) == 2 and f.chats[0]["start"].startswith("2026-11-11 21:13") and f.chats[1]["start"].startswith("2026-11-12")


def test_known_case_grade_stale(tmp_path):
    path = db(tmp_path); seed(path)
    f = scan(path)["scene_profile"]
    assert "stale" in f.codes and "大三" in f.problems[0] and "大二" in f.problems[0]


def test_clean_event_not_flagged(tmp_path):
    path = db(tmp_path); seed(path)
    assert "event_ok" not in scan(path)


def test_quote_number_split_thread_source(tmp_path):
    path = db(tmp_path); seed(path)
    with store.transaction(path) as c:
        mem(c, "event_a", "event", "下雨买伞的事", "她说「伞是蓝色的」，花了35块。", "2026-11-13", evidence=(30,))
        c.execute("UPDATE raw_messages SET extra='{\"superseded\": 1}' WHERE id=31")
        c.execute("INSERT INTO threads VALUES ('th1','六级单词进度','', '', '')")
        c.execute("INSERT INTO thread_entries VALUES ('th1','event_ok','2026-11-13','复习520个','organize','')")
    got = scan(path)
    assert {"quote", "number", "split"} <= got["event_a"].codes
    assert "split" in got["event_ok"].codes and "thread" in got["event_ok"].codes and "source" in got["event_ok"].codes


def test_grade_future_or_quoted_not_stale(tmp_path):
    assert badscan.grade_claims("她说「我现在大二」。大三寒假前要选，下学期大四。") == []
    assert badscan.grade_claims("小满大二，在准备考试") == ["大二"]


def test_report_has_id_title_problem_chat_and_totals(tmp_path):
    path = db(tmp_path); seed(path)
    with store.reading(path) as conn:
        fs = badscan.scan(conn)
        segs = rescan.plan(conn, rescan.bad_events(conn))
    text = badscan.report(fs, rescan.estimate(segs), db_label="test", total={"event": 2, "scene": 1})
    assert "### event_cc" in text and "记账小程序同步出错" in text and "原话 10~14" in text
    assert "有问题的共 2 条" in text and "调模型约" in text


class FakeOrg:
    def __init__(self):
        self.calls = []

    async def __call__(self, path, seg, llm, **kw):
        self.calls.append(seg.id)
        llm_reply = {"events": [{"action": "new", "title": "新版", "body": "重新整理的正文足够长足够长" * 3,
                                 "evidence": list(range(1, len(seg.messages) + 1))}]}
        plan = organize.validate(llm_reply, seg, [], [])
        return organize.Result("done", organize.write(path, seg, plan, [], model="fake", attempts=1))


def test_dry_run_writes_nothing(tmp_path, capsys):
    path = db(tmp_path); seed(path)
    before = path.read_bytes()
    assert rescan.main([str(path)]) == 0
    out = json.loads(capsys.readouterr().out.splitlines()[0])
    assert out["dry_run"] and out["events"] == 1 and out["segments"] == 2 and out["calls"] >= 2
    assert path.read_bytes() == before and not list(tmp_path.glob("*.before-rescan-*"))


def test_apply_backs_up_outdates_old_and_new_goes_to_pending(tmp_path):
    path = db(tmp_path); seed(path)
    with store.reading(path) as conn:
        ids = rescan.bad_events(conn)
        segs = rescan.plan(conn, ids)
    fake = FakeOrg()
    got = asyncio.run(rescan.apply(path, object(), ids, segs, organizer=fake, stamp="T"))
    assert len(fake.calls) == 2 and len(got["new"]) == 2 and got["outdated"] == ["event_cc"]
    bak = tmp_path / "m.before-rescan-T.sqlite3"
    with sqlite3.connect(bak) as b:
        assert b.execute("SELECT status FROM memories WHERE id='event_cc'").fetchone()[0] == "active"
    with store.reading(path) as conn:
        old = conn.execute("SELECT status, body FROM memories WHERE id='event_cc'").fetchone()
        assert old["status"] == "outdated" and "81.4" in old["body"]           # 不删、不覆盖
        assert conn.execute("SELECT count(*) FROM revisions WHERE memory_id='event_cc'").fetchone()[0] >= 1
        pending = {r[0] for r in conn.execute("SELECT id FROM drafts WHERE status='pending'")}   # 11-22 起新版进待处理
        assert set(got["new"]) <= pending
        assert conn.execute("SELECT count(*) FROM relations WHERE a='event_cc' AND type='continues'").fetchone()[0] == 2


def test_apply_refuses_without_model(tmp_path):
    path = db(tmp_path); seed(path)
    import pytest
    with pytest.raises(RuntimeError):
        asyncio.run(rescan.apply(path, None, ["event_cc"], [], organizer=FakeOrg(), stamp="T"))
    assert not list(tmp_path.glob("*.before-rescan-*"))


def test_default_organizer_is_fixed_organize():
    import inspect
    assert inspect.signature(rescan.apply).parameters["organizer"].default is organize.organize


def test_check_threads_drops_passing_mention_and_bad_note_numbers():
    body = "六级作文只拿8分\n" + "。".join(["作文的毛病在语法"] * 20) + "。单词也要背"
    assert organize.check_threads([{"name": "六级单词进度", "note": "x"}], body, "") == []
    body2 = "背六级单词。六级单词清完了。做了一篇阅读"
    got = organize.check_threads([{"name": "六级单词进度", "note": "5题对4个"}], body2, "五个题对四个，对了4个")
    assert got == [{"name": "六级单词进度", "note": ""}]
    ok = organize.check_threads([{"name": "六级单词进度", "note": "复习520个"}], body2, "复习了520个")
    assert ok[0]["note"] == "复习520个"


class FakeLLM:
    model = "fake"

    def __init__(self, fail=False):
        self.fail, self.n = fail, 0

    async def complete(self, purpose, system, user, **kw):
        from weimian_memory.llm import LLMError, Reply
        self.n += 1
        if self.fail:
            raise LLMError("挂了")
        n = user.count("\n[") - user.count("\n[E")
        return Reply(json.dumps({"events": [{"action": "new", "title": "新版", "body": "重新整理的正文" * 5,
                                             "evidence": list(range(1, max(n, 1) + 1))}]}), {"input": 1000, "output": 300})


def test_apply_stops_on_call_limit_and_keeps_untouched_old(tmp_path):
    path = db(tmp_path); seed(path)
    with store.reading(path) as conn:
        ids = rescan.bad_events(conn); segs = rescan.plan(conn, ids)
    got = asyncio.run(rescan.apply(path, FakeLLM(), ids, segs, stamp="T", max_calls=1))
    assert got["calls"] == 1 and "上限" in got["stopped"] and len(got["left_segments"]) == 1


def test_apply_stops_after_three_failures(tmp_path):
    path = db(tmp_path); seed(path)
    with store.transaction(path) as c:
        for k in range(4):
            raw(c, 100 + k, "user", "很长很长的一段关于别的事情的聊天内容足够四十字" * 2, t("11-1" + str(5 + k), "10:00"))
            mem(c, f"event_x{k}", "event", f"别的事{k}", "正文", "2026-11-1" + str(5 + k), evidence=(100 + k,))
            mem(c, f"event_y{k}", "event", f"别的事{k}复制", "正文", "2026-11-1" + str(5 + k), evidence=(100 + k,))
    with store.reading(path) as conn:
        ids = rescan.bad_events(conn); segs = rescan.plan(conn, ids)
    assert len(segs) >= 4
    llm = FakeLLM(fail=True)
    got = asyncio.run(rescan.apply(path, llm, ids, segs, stamp="T"))
    assert got["stopped"].startswith("连续失败") and got["done_segments"] == 3 and got["left_segments"]
    with store.reading(path) as conn:      # 没轮到的段，旧 Event 还是 active
        left = {m for s in segs[3:] for m in [x for x in ids]}
        assert conn.execute("SELECT count(*) FROM memories WHERE status='active' AND id IN ('event_x3','event_y3')").fetchone()[0] == 2


def test_plan_skips_messages_owned_by_good_events(tmp_path):
    path = db(tmp_path); seed(path)
    with store.transaction(path) as c:
        raw(c, 15, "user", "另外今天中午吃了麻辣烫，加了好多土豆片和宽粉，很好吃", t("11-11", "21:20"))
        mem(c, "event_food", "event", "麻辣烫", "她中午吃了麻辣烫，加了土豆片和宽粉。", "2026-11-11", evidence=(15,))
    with store.reading(path) as conn:
        segs = rescan.plan(conn, ["event_cc"])
    assert all(m.id != 15 for s in segs for m in s.messages)


def test_compare_and_delete(tmp_path):
    from weimian_memory import rescan_compare as rc
    path = db(tmp_path); seed(path)
    with store.reading(path) as conn:
        ids = rescan.bad_events(conn); segs = rescan.plan(conn, ids)
    got = asyncio.run(rescan.apply(path, object(), ids, segs, organizer=FakeOrg(), stamp="T"))
    with store.transaction(path) as c:      # 再造一条被 Scene 引用的旧 Event 和一条没新对应的
        mem(c, "event_s", "event", "被引用", "x", "2026-11-13", evidence=(30,))
        c.execute("UPDATE memories SET status='outdated' WHERE id='event_s'")
        mem(c, "scene_s", "scene", "写成的", "x", "2026-11-13", source_event="event_s")
        raw(c, 40, "user", "孤零零的一句话没有人整理它但是足够长足够长足够长", t("11-20", "10:00"))
        mem(c, "event_lone", "event", "没新对应", "x", "2026-11-20", evidence=(40,))
        c.execute("UPDATE memories SET status='outdated' WHERE id='event_lone'")
    with store.reading(path) as conn:
        rows = {r["old"]: r for r in rc.compare(conn, ["event_cc", "event_s", "event_lone"], got["new"])}
    assert rows["event_cc"]["action"] == "delete" and rows["event_cc"]["passed"]
    assert rows["event_lone"]["action"] == "keep" and "没有新对应" in rows["event_lone"]["reasons"][0]
    assert rows["event_s"]["scene"] == "scene_s"
    with store.transaction(path) as conn:
        assert rc.delete(conn, ["event_cc", "event_ok"]) == 1            # event_ok 还是 active，不删
    with store.reading(path) as conn:
        assert conn.execute("SELECT count(*) FROM memories WHERE id='event_cc'").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM evidence WHERE memory_id='event_cc'").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM raw_messages WHERE id=10").fetchone()[0] == 1     # 原话不动
        assert conn.execute("SELECT status FROM memories WHERE id='event_ok'").fetchone()[0] == "active"


def test_apply_rejects_old_migration_draft_and_tags_new(tmp_path):
    path = db(tmp_path); seed(path)
    from weimian_memory import drafts
    with store.transaction(path) as conn:
        drafts.insert(conn, title="旧稿", body="旧", date="2026-10-01", raw_ids=[1], origin="event-migration",
                      source_event_id="event_cc", draft_id="d_old")
    with store.reading(path) as conn:
        ids = rescan.bad_events(conn)
        segs = rescan.plan(conn, ids)
    got = asyncio.run(rescan.apply(path, object(), ids, segs, organizer=FakeOrg(), stamp="T"))
    assert got["old_drafts_rejected"] == 1
    with store.reading(path) as conn:
        old = conn.execute("SELECT status, reason FROM drafts WHERE id='d_old'").fetchone()
        assert old["status"] == "rejected" and got["new"][0] in old["reason"]
        extra = json.loads(conn.execute("SELECT extra FROM drafts WHERE id=?", (got["new"][0],)).fetchone()[0])
        assert extra["rescan_of"] == ["event_cc"]
