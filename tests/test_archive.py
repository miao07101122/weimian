"""存原话（archive.py + turns.RecallHooks.after）：一轮存两行、不重复、重 roll 换掉旧回复、自由活动只存一行。"""
from weimian_memory import archive, organize, store
from weimian_memory.sessions import context_from_headers
from tests.test_turns import MAIN, REROLL, RUNTIME, TOOL_CALL, first, go, hooks_for

AUTO = context_from_headers("ayu-home-autonomy", "ayu-home-autonomy")


def raw(path, session="main"):
    with store.reading(path) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, role, text, source, message_id, ts, coalesce(json_extract(extra,'$.superseded'),0) AS gone, "
            "json_extract(extra,'$.weimian_wake_stub') AS stub FROM raw_messages WHERE session=? AND source=? ORDER BY id",
            (session, archive.SOURCE))]


async def turn(hooks, ctx, messages, reply="嗯"):
    await hooks.before(ctx, messages)
    await hooks.after(ctx, messages, {"role": "assistant", "content": reply})


def test_one_turn_stores_her_words_and_final_reply_once(tmp_path):
    hooks, tools = hooks_for(tmp_path)
    msgs = first("今天好累\n[附件:a.png](/api/attachments/0123456789abcdef0123456789abcdef?name=a.png)")
    go(turn(hooks, MAIN, msgs, "抱抱"))
    go(turn(hooks, MAIN, msgs, "抱抱"))                                     # 原样重试：不重复存
    got = raw(tools.path)
    assert [(r["role"], r["text"]) for r in got] == [
        ("user", "今天好累\n[附件:a.png](/api/attachments/0123456789abcdef0123456789abcdef?name=a.png)"), ("assistant", "抱抱")]
    assert got[0]["ts"] <= got[1]["ts"]
    with store.reading(tools.path) as conn:                                 # 整理读得到，召回卡片和时间没混进去
        loaded = organize.load(conn, ["main"], 0, got[1]["ts"] + 1)
    assert [m.text for m in loaded][-2:] == [got[0]["text"], "抱抱"]
    assert "weimian_live_context" not in got[0]["text"] and "weimian_current_time" not in got[0]["text"]


def test_tool_loop_stores_only_the_final_reply(tmp_path):
    hooks, tools = hooks_for(tmp_path)
    msgs = first("帮我查一下")

    async def scenario():
        await hooks.before(MAIN, msgs)
        await hooks.after(MAIN, msgs, TOOL_CALL)
        assert raw(tools.path) == []                                        # 还在调工具，不存
        more = [*msgs, TOOL_CALL, {"role": "tool", "tool_call_id": "c1", "content": "结果"}]
        await hooks.before(MAIN, more)
        await hooks.after(MAIN, more, {"role": "assistant", "content": "查到了"})
    go(scenario())
    assert [(r["role"], r["text"]) for r in raw(tools.path)] == [("user", "帮我查一下"), ("assistant", "查到了")]


def test_reroll_replaces_old_reply_unless_already_used_as_evidence(tmp_path):
    hooks, tools = hooks_for(tmp_path)
    msgs = first("讲个笑话")
    go(turn(hooks, MAIN, msgs, "第一版"))
    go(turn(hooks, REROLL, msgs, "第二版"))
    got = raw(tools.path)
    assert [(r["role"], r["text"], r["gone"]) for r in got] == [("user", "讲个笑话", 0), ("assistant", "第一版", 1),
                                                                 ("assistant", "第二版", 0)]
    with store.reading(tools.path) as conn:
        texts = [m.text for m in organize.load(conn, ["main"], 0, got[-1]["ts"] + 1)]
    assert "第一版" not in texts and "第二版" in texts
    with store.transaction(tools.path) as conn:                             # 第二版已被写进某条 Event 的证据：再 roll 也不动它
        memory_id = conn.execute("SELECT id FROM memories LIMIT 1").fetchone()[0]
        conn.execute("INSERT INTO evidence (memory_id, role, text, at, ts, session, message_id, raw_id, active) "
                     "VALUES (?,?,?,?,?,?,?,?,1)", (memory_id, "assistant", "第二版", "", 0, "main", "", got[-1]["id"]))
    go(turn(hooks, REROLL, msgs, "第三版"))
    assert [(r["text"], r["gone"]) for r in raw(tools.path)][1:] == [("第一版", 1), ("第二版", 0), ("第三版", 0)]


def test_autonomy_stores_one_line_stub_with_configured_name(tmp_path):
    hooks, tools = hooks_for(tmp_path)
    hooks.names = {"ai_name": "阿澈", "user_name": "小满"}
    prompt = "你现在可以自由活动。现在是 2026-11-11T20:02，下面是一大段计划材料……" + "材料" * 200
    go(turn(hooks, AUTO, [{"role": "system", "content": "人设"}, {"role": "user", "content": prompt}], "我去看看邮箱"))
    got = raw(tools.path, "ayu-home-autonomy")
    assert [(r["role"], r["text"], r["stub"]) for r in got] == [("user", "（阿澈自主唤醒，11-11 20:02）", 1),
                                                                 ("assistant", "我去看看邮箱", None)]


def test_next_turn_is_a_new_row_and_empty_reply_is_not_stored(tmp_path):
    hooks, tools = hooks_for(tmp_path)
    a = first("在吗")
    go(turn(hooks, MAIN, a, "在"))
    b = first("在吗", history=[{"role": "user", "content": "在吗"}, {"role": "assistant", "content": "在"}])
    go(turn(hooks, MAIN, b, "还在"))                                        # 同样的字、下一句：算新的一轮
    go(turn(hooks, MAIN, first("你好"), ""))                                # 空回复不存
    assert [(r["role"], r["text"]) for r in raw(tools.path)] == [("user", "在吗"), ("assistant", "在"),
                                                                  ("user", "在吗"), ("assistant", "还在")]


def test_stored_even_when_prepared_snapshot_is_gone(tmp_path):
    hooks, tools = hooks_for(tmp_path)
    msgs = first("服务重启过")
    go(hooks.after(MAIN, msgs, {"role": "assistant", "content": "没事"}))   # 没经过 before（比如中途重启）
    assert [(r["role"], r["text"]) for r in raw(tools.path)] == [("user", "服务重启过"), ("assistant", "没事")]


def test_wake_stub_without_time_uses_now():
    from datetime import datetime
    assert archive.wake_stub("没有时间", "阿澈", datetime(2026, 1, 2, 3, 4, tzinfo=archive.BEIJING)) == "（阿澈自主唤醒，01-02 03:04）"


def test_burst_of_her_messages_before_one_reply_are_all_stored_in_order(tmp_path):
    """她连发几条才等到回复：每条都存（以前只存最后一条）；重 roll 不重复存；上一轮的话不会再存一遍。"""
    hooks, tools = hooks_for(tmp_path)
    old = [{"role": "user", "content": "早"}, {"role": "assistant", "content": "早。"}]
    msgs = old + [{"role": "user", "content": "我知道你为什么选37了"}, {"role": "system", "content": "（运行时提示）"},
                  {"role": "user", "content": "好像说ai都很喜欢7"}, {"role": "user", "content": "说明咱俩还挺有缘的"}]
    go(turn(hooks, MAIN, msgs, "有缘。<inner_voice>她记得我选的数字。</inner_voice>"))
    go(turn(hooks, MAIN, msgs, "确实有缘。"))
    got = raw(tools.path)
    assert [(r["role"], r["text"]) for r in got if r["role"] == "user"] == [
        ("user", "我知道你为什么选37了"), ("user", "好像说ai都很喜欢7"), ("user", "说明咱俩还挺有缘的")]
    assert [r["text"] for r in got if r["role"] == "assistant"] == ["有缘。", "确实有缘。"]      # 心声不进原话
    users = [r for r in got if r["role"] == "user"]
    assert users[0]["ts"] < users[1]["ts"] < users[2]["ts"]
    with store.reading(tools.path) as conn:
        loaded = organize.load(conn, ["main"], 0, got[-1]["ts"] + 1)
    assert [m.text for m in loaded if m.id in {u["id"] for u in users}] == [u["text"] for u in users]


def test_reroll_back_to_an_earlier_identical_reply_keeps_only_that_one(tmp_path):
    """A → 重 roll 成 B → 再重 roll 又回到 A（同样的字）：整理只读到最后留下的 A，B 被标掉。"""
    path = tmp_path / "t.sqlite3"
    store.init(path)
    for n, (reply, reroll) in enumerate([("第一版", False), ("第二版", True), ("第一版", True)]):
        archive.record(path, "main", "turn1", "讲个笑话", reply, reroll=reroll, now=100 + n)
    with store.reading(path) as conn:
        assert [m.text for m in organize.load(conn, ["main"], 0, 1000)] == ["讲个笑话", "第一版"]
    archive.record(path, "main", "turn1", "讲个笑话", "第一版", now=200)      # 原样重试（不是重 roll）：不变
    with store.reading(path) as conn:
        assert [m.text for m in organize.load(conn, ["main"], 0, 1000)] == ["讲个笑话", "第一版"]
