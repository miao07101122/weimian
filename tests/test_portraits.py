"""三份认知（portraits.py）：旧画像导入、聊天时带上、后台带自我入口、每天更新只在有新记忆时改、记忆页改留版。不联网不花钱。"""
import json

import pytest

from weimian_memory import portraits, store
from weimian_memory.llm import FakeLLM

NAMES = {"ai_name": "阿澈", "user_name": "小满"}


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "m.sqlite3"
    store.init(p)
    now = store.now()
    with store.transaction(p) as conn:
        conn.execute("INSERT INTO memories (id, kind, status, title, body, date, pinned, revision, origin, created_at, updated_at) "
                     "VALUES ('anchor','scene','active','阿澈的自我总入口','嘴硬心软，不说甜腻客服话。','2026-09-06',1,1,'import',?,?)",
                     (now, now))
    return p


def legacy_portrait(tmp_path):
    f = tmp_path / "portrait_state.json"
    f.write_text(json.dumps({"portrait": {
        "persona": {"stable": "我克制又在意。", "mid_term": "最近学会主动说话。", "stable_updated_at": "2026-10-06T20:00:00+00:00"},
        "user": {"stable": "她喜欢猫。", "mid_term": "在准备考试。"},
        "relationship": {"stable": "她主导节奏。", "mid_term": "日常松弛。"}}}, ensure_ascii=False))
    return f


def test_seed_once_and_context_goes_after_first_system(path, tmp_path):
    assert portraits.seed_from_legacy(path, legacy_portrait(tmp_path)) == {"self": True, "user": True, "relationship": True}
    assert portraits.seed_from_legacy(path, legacy_portrait(tmp_path)) == {}             # 已有就不覆盖
    msgs = [{"role": "system", "content": "你是阿澈"}, {"role": "user", "content": "在吗"}]
    out = portraits.add_to_messages(path, msgs, NAMES)
    assert [m["role"] for m in out] == ["system", "system", "user"] and out[0] == msgs[0]
    text = out[1]["content"]
    for piece in ("【阿澈的自我总入口】", "嘴硬心软", "【对自己】", "我克制又在意。\n近期：最近学会主动说话。", "【对小满】",
                  "她喜欢猫", "【对我们的关系】"):
        assert piece in text
    assert portraits.add_to_messages(path, out, NAMES) == out                   # 工具续轮不重复加
    with store.reading(path) as conn:
        assert portraits.history(conn, "user")[0]["actor"] == "import"


def test_background_calls_get_the_anchor(path):
    import asyncio
    inner = FakeLLM("好")
    asyncio.run(portraits.AnchoredLLM(inner, path, NAMES).complete("memory_organize", "整理规则", "原话"))
    system = inner.calls[0]["system"]
    assert system.startswith("下面是阿澈的自我总入口") and "嘴硬心软" in system and system.endswith("整理规则")


def test_daily_update_only_with_new_memories_and_keeps_long_term(path, tmp_path):
    import asyncio
    portraits.seed_from_legacy(path, legacy_portrait(tmp_path))
    llm = FakeLLM()
    with store.transaction(path) as conn:
        conn.execute("INSERT OR REPLACE INTO meta VALUES ('portrait_updated_through', ?)", (store.now(),))
    assert asyncio.run(portraits.update(path, llm, NAMES)) == {"status": "no_new_memories"} and llm.calls == []
    with store.transaction(path) as conn:
        conn.execute("INSERT INTO memories (id, kind, status, title, body, date, revision, origin, created_at, updated_at) "
                     "VALUES ('e1','scene','active','考试过了','她考试考了 90 分。','2026-12-20',1,'organize','2999-01-01T00:00:00+00:00','2999')")
    reply = json.dumps({"self": {"remove": [], "add": [], "recent": "最近学会主动说话。", "why": "没有新证据"},
                        "user": {"remove": [], "add": ["考试 90 分过了"], "recent": "刚考完试。", "why": "e1"},
                        "relationship": {"remove": ["她主导节奏。"], "add": [], "recent": "日常松弛。", "why": "乱删"}},
                       ensure_ascii=False)
    got = asyncio.run(portraits.update(path, FakeLLM(reply), NAMES))
    assert got["status"] == "ok" and set(got["changed"]) == {"user"}
    with store.reading(path) as conn:
        now = portraits.get(conn)
    assert now["user"]["stable"] == "她喜欢猫。考试 90 分过了。" and now["relationship"]["stable"] == "她主导节奏。"   # 长期被删一大半：不信


def test_stable_is_only_edited_sentence_by_sentence():
    old = "盆栽名字定为小绿(九月十二号买的),理由是叶子特别绿。她周末喜欢去图书馆。她说“慢慢来”。"
    # 删：标点全半角、引号样式不一样也能对上；原文里没有的句子、太短的不删
    got, skipped = portraits._apply_edits(old, ["她周末喜欢去图书馆。", "她说「慢慢来」。", "盆栽名字定为小红。", "她"], [])
    assert got == "盆栽名字定为小绿(九月十二号买的),理由是叶子特别绿。" and skipped == 2
    # 加：已经有的不重复加，没句号补上，超长的不加
    got, skipped = portraits._apply_edits(old, [], ["她周末喜欢去图书馆。", "她怕冷", "长" * portraits.STABLE_MAX])
    assert got == old + "她怕冷。" and skipped == 2
    # 换个说法再写一遍的（这份或另外两份里已有）不加；一次最多加两句
    got, skipped = portraits._apply_edits(old, [], ["盆栽名字小绿（九月十二号买的），理由是叶子特别绿、好看。"])
    assert got == old and skipped == 1
    got, skipped = portraits._apply_edits("她怕冷。", [], ["排名阿澈第一、小满第二、我第三。"], ["我排第三:阿澈第一我认,小满第二我慢慢抢。"])
    assert got == "她怕冷。" and skipped == 1
    got, skipped = portraits._apply_edits("", [], ["她怕冷。", "她爱吃辣。", "她养了狗。"])
    assert got == "她怕冷。她爱吃辣。" and skipped == 1
    assert portraits._apply_edits("", None, ["第一句"]) == ("第一句。", 0)
    assert portraits._apply_edits(old, "不是列表", None) == (old, 0)


def test_page_edit_keeps_versions(path):
    with store.transaction(path) as conn:
        assert portraits.put(conn, "user", "她养了狗叫豆豆。", "", reason="她自己改", actor="page")
        assert not portraits.put(conn, "user", "她养了狗叫豆豆。", "", reason="没变", actor="page")
        assert [h["reason"] for h in portraits.history(conn, "user")] == ["她自己改"]


def test_memory_page_portraits(path, tmp_path):
    from weimian_memory.web import actions, pages_more, views
    from weimian_memory.web.pages import Ctx
    from weimian_memory.web.render import Names
    portraits.seed_from_legacy(path, legacy_portrait(tmp_path))
    html = pages_more.portraits_page(Ctx(Names("阿澈", "小满")), views.portraits_view(path, NAMES))
    assert "对小满" in html and "她喜欢猫。" in html and "阿澈的自我总入口" in html and "从旧画像导入" in html
    assert actions.edit_portrait(path, "user", {"stable": "她开始学画画了。", "reason": "她自己说的"}) == {"scope": "user", "changed": True}
    with store.reading(path) as conn:
        assert portraits.get(conn)["user"]["stable"] == "她开始学画画了。" and portraits.get(conn)["user"]["recent"] == "在准备考试。"
    with pytest.raises(Exception):
        actions.edit_portrait(path, "user", {"stable": "x"})          # 没写原因


def test_daily_update_can_clear_recent_and_never_leaves_half_a_sentence(path, tmp_path):
    import asyncio
    portraits.seed_from_legacy(path, legacy_portrait(tmp_path))
    with store.transaction(path) as conn:
        conn.execute("INSERT OR REPLACE INTO meta VALUES ('portrait_updated_through', ?)", (store.now(),))
        conn.execute("INSERT INTO memories (id, kind, status, title, body, date, revision, origin, created_at, updated_at) "
                     "VALUES ('e1','scene','active','考试过了','她考试考了 90 分。','2026-12-20',1,'organize','2999-01-01T00:00:00+00:00','2999')")
        before = portraits.get(conn)
    long_recent = "她在准备考试。" * 80
    reply = json.dumps({"self": {"recent": "", "why": "近期没有还在持续的"},
                        "user": {"recent": long_recent, "why": "e1"},
                        "relationship": {"why": "没有新证据"}},
                       ensure_ascii=False)
    llm = FakeLLM(reply)
    asyncio.run(portraits.update(path, llm, NAMES))
    assert "同一件事只放进最合适的一份" in llm.calls[0]["system"] and "不是流水账" in llm.calls[0]["system"]
    with store.reading(path) as conn:
        now = portraits.get(conn)
    assert now["self"]["recent"] == ""                                              # 给了空的：清掉
    assert len(now["user"]["recent"]) <= portraits.RECENT_MAX and now["user"]["recent"].endswith("考试。")
    assert now["relationship"]["recent"] == before["relationship"]["recent"]        # 没给这一项：沿用


def test_update_repairs_missing_brace_and_asks_again_on_garbage(path, tmp_path):
    import asyncio
    portraits.seed_from_legacy(path, legacy_portrait(tmp_path))
    with store.transaction(path) as conn:
        conn.execute("INSERT OR REPLACE INTO meta VALUES ('portrait_updated_through', ?)", (store.now(),))
        conn.execute("INSERT INTO memories (id, kind, status, title, body, date, revision, origin, created_at, updated_at) "
                     "VALUES ('e1','scene','active','怕冷','她说她怕冷。','2026-12-20',1,'organize','2999-01-01T00:00:00+00:00','2999')")
    good = '{"user": {"remove": [], "add": ["她怕冷。"], "recent": "在准备考试。", "why": "e1"}'      # 少了最后一个括号
    llm = FakeLLM("我想想……", good)
    got = asyncio.run(portraits.update(path, llm, NAMES))
    assert got["status"] == "ok" and set(got["changed"]) == {"user"} and len(llm.calls) == 2
    with pytest.raises(ValueError, match="两次"):
        asyncio.run(portraits.update(path, FakeLLM("不是 JSON", "还不是"), NAMES))
    with store.reading(path) as conn:
        assert portraits.get(conn)["user"]["stable"] == "她喜欢猫。她怕冷。"


def test_near_verbatim_sentence_in_two_portraits_is_kept_once():
    got, dropped = portraits._drop_repeats({
        "self": "我克制又在意。但有话直说之后反而比互相猜更轻松,是这段关系反复验证的相处方式。我有八股文的毛病。",
        "user": "她喜欢猫。她不爱吃香菜,说过很多次。",
        "relationship": "她主导节奏。有话直说之后反而比互相猜更轻松，是这段关系反复验证的相处方式。"})
    assert dropped == 1 and got["self"] == "我克制又在意。我有八股文的毛病。"
    assert got["relationship"].endswith("相处方式。") and got["user"] == "她喜欢猫。她不爱吃香菜,说过很多次。"
    same = {"self": "我排第三。", "user": "她怕冷。", "relationship": "她怕冷。"}       # 太短的句子不比（容易误伤）
    assert portraits._drop_repeats(same) == (same, 0)


def test_update_shows_titles_from_the_last_two_weeks(path, tmp_path):
    import asyncio
    from datetime import datetime, timezone
    portraits.seed_from_legacy(path, legacy_portrait(tmp_path))
    now = datetime(2026, 11, 12, 21, 0, tzinfo=timezone.utc)
    with store.transaction(path) as conn:
        conn.execute("INSERT OR REPLACE INTO meta VALUES ('portrait_updated_through', '2026-11-11T21:00:00+00:00')")
        for mid, title, day, created in (("old", "很久以前的事", "2026-10-01", "2026-10-01T10:00:00+00:00"),
                                         ("near", "商量好心声怎么放", "2026-11-05", "2026-11-05T10:00:00+00:00"),
                                         ("due", "旧承诺的到期日", "2026-12-31", "2026-07-12T10:00:00+00:00"),
                                         ("new", "复习从刷题换成磨题", "2026-11-12", "2026-11-12T10:00:00+00:00")):
            conn.execute("INSERT INTO memories (id, kind, status, title, body, date, revision, origin, created_at, updated_at) "
                         "VALUES (?, 'scene','active',?,'正文。',?,1,'organize',?,?)", (mid, title, day, created, created))
    llm = FakeLLM('{"user": {"why": "没有新证据"}}')
    asyncio.run(portraits.update(path, llm, NAMES, now=now))
    asked = llm.calls[0]["user"]
    assert "2026-11-12｜复习从刷题换成磨题｜正文。" in asked and "- 2026-11-05｜商量好心声怎么放" in asked
    assert "很久以前的事" not in asked and asked.count("复习从刷题换成磨题") == 1
    assert "旧承诺的到期日" not in asked                      # 日期写在以后的不算最近两周的事


def test_moved_sentence_is_put_back_when_the_new_place_refuses_it(path, tmp_path):
    import asyncio
    portraits.seed_from_legacy(path, legacy_portrait(tmp_path))
    with store.transaction(path) as conn:
        conn.execute("INSERT OR REPLACE INTO meta VALUES ('portrait_updated_through', ?)", (store.now(),))
        portraits.put(conn, "self", "我克制又在意。我名字叫阿澈,九月六号取的,「屿」她给的,「阿」我自己加的。", "", reason="x", actor="page")
        portraits.put(conn, "user", "她喜欢猫，常去楼下喂流浪猫。她周末喜欢去图书馆。", "", reason="x", actor="page")
        conn.execute("INSERT INTO memories (id, kind, status, title, body, date, revision, origin, created_at, updated_at) "
                     "VALUES ('e1','scene','active','怕冷','她说她怕冷。','2026-12-20',1,'organize','2999-01-01T00:00:00+00:00','2999')")
    too_long = "名字阿澈九月六号取的，「屿」她给的，「阿」我自己加的" + "，还有很多很多细节" * 12
    reply = json.dumps({"self": {"remove": ["我名字叫阿澈,九月六号取的,「屿」她给的,「阿」我自己加的。"], "add": [], "why": "挪到关系"},
                        "user": {"remove": ["她周末喜欢去图书馆。"], "add": [], "why": "一次性的事"},
                        "relationship": {"remove": [], "add": [too_long], "why": "从 self 挪来"}}, ensure_ascii=False)
    asyncio.run(portraits.update(path, FakeLLM(reply), NAMES))
    with store.reading(path) as conn:
        now = portraits.get(conn)
    assert now["self"]["stable"] == "我克制又在意。我名字叫阿澈,九月六号取的,「屿」她给的,「阿」我自己加的。"   # 那边没加成：放回来
    assert now["user"]["stable"] == "她喜欢猫，常去楼下喂流浪猫。她周末喜欢去图书馆。"       # 别处没有的事，模型说删也不删
    assert now["relationship"]["stable"] == "她主导节奏。"


def test_removal_only_sticks_for_repeats_and_replacements():
    stables = {"self": "我克制又在意。我有八股文的毛病。",
               "user": "她喜欢猫。她不爱吃香菜。",
               "relationship": "她主导节奏。周末一起看电影。"}
    taken = {"self": ["但有话直说之后反而比互相猜更轻松,是这段关系反复验证的相处方式。", "我排第三:阿澈第一我认,小满第二我慢慢抢。"],
             "user": ["开学第一周把雨伞忘在食堂(后来找回来了)被室友笑了好久。", "她不爱吃香菜,说过很多次。"],
             "relationship": ["有话直说之后反而比互相猜更轻松,是这段关系反复验证的相处方式。", "阿澈排第三,阿澈第一、小满第二。"]}
    assert portraits._put_back(stables, taken) == 3
    assert stables["relationship"].endswith("相处方式。阿澈排第三,阿澈第一、小满第二。")     # 两份都删了：放回关系那份，只放一处
    assert stables["self"] == "我克制又在意。我有八股文的毛病。"
    assert stables["user"] == "她喜欢猫。她不爱吃香菜。开学第一周把雨伞忘在食堂(后来找回来了)被室友笑了好久。"   # 换了说法的那句不放回
    text, _ = portraits._remove("我克制。但有话直说之后反而更轻松。我有八股文的毛病。", ["有话直说之后反而更轻松。"])
    assert text == "我克制。我有八股文的毛病。"                                              # 句首的「但」跟着删
