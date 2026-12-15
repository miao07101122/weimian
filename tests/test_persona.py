"""防撤退（persona.py）：只在下一轮带、过期、冷却、阈值、并发、模型出错、重 roll、名字不写死。
心绪评估已删除：init 不再建、不读、不删旧心绪表，库里已有的旧记录原样留着。不联网、不花钱。"""
import ast
import asyncio
import json

from weimian_memory import persona, store
from weimian_memory.llm import FakeLLM, LLMError, Reply
from weimian_memory.persona import AntiRetreatFeature
from weimian_memory.sessions import context_from_headers
from weimian_memory.turns import RecallHooks, advance_round
from tests.tool_helpers import make

SIGNAL = '{"signal": true, "kind": "conflict", "confidence": 0.82}'
QUIET = '{"signal": false, "kind": "none", "confidence": 0.3}'


def db(tmp_path):
    path = tmp_path / "m.sqlite3"
    persona.init(path)
    return path


def chat(text, history=()):
    return [{"role": "system", "content": "人设"}, *history, {"role": "user", "content": text},
            {"role": "system", "content": "现在 10:00", "_weimian_runtime_context": True}]


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class Gate:
    """模型一直等到 event.set() 才回（看并发时会不会重复跑）。"""
    model = "gate"

    def __init__(self, reply=SIGNAL):
        self.reply, self.calls, self.event = reply, [], asyncio.Event()

    async def complete(self, purpose, system, user, *, max_tokens=4096, temperature=None, session=""):
        self.calls.append(user)
        await self.event.wait()
        return Reply(self.reply)


async def turn(feature, path, session, round_no, text, reply="嗯", history=()):
    """和 turns.RecallHooks 一样的顺序：prepare → delivered → 轮数 +1 → after_reply。返回 prepare 给的文字。"""
    msgs = chat(text, history)
    got, receipt = await feature.prepare(session, round_no, text, msgs)
    await asyncio.to_thread(feature.delivered, session, round_no, receipt)
    await asyncio.to_thread(advance_round, path, session, round_no)
    await feature.after_reply(session, round_no, text, reply, msgs)
    return got


async def until(predicate):
    for _ in range(500):
        if predicate():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("等太久")


def test_init_only_builds_retreat_and_voice_tables_and_leaves_old_mood_data(tmp_path):
    path = tmp_path / "m.sqlite3"
    store.init(path)
    with store.transaction(path) as conn:                                # 旧库里已有的心绪表和记录
        conn.execute("CREATE TABLE persona_events (id INTEGER PRIMARY KEY, inner_thought TEXT)")
        conn.execute("INSERT INTO persona_events VALUES (7, '旧的碎碎念')")
    persona.init(path)
    persona.init(path)                                                   # 反复跑也没事
    with store.reading(path) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        old = [tuple(r) for r in conn.execute("SELECT id, inner_thought FROM persona_events")]
    assert {"anti_retreat_state", "inner_voices", "voice_links"} <= tables
    assert not tables & {"persona_sessions", "persona_global"}           # 心绪的表不再建
    assert old == [(7, "旧的碎碎念")]                                    # 旧数据不动
    assert not hasattr(persona, "PersonaFeature") and not hasattr(persona, "overview")
    assert persona.retreat_state(path, "main") is None                   # 没判断过


def test_names_come_from_settings_and_payload_shape(tmp_path):
    path = db(tmp_path)
    system = AntiRetreatFeature(path, None, ai_name="阿克", user_name="阿喵").system
    assert "阿克" in system and "阿喵" in system and "{ai_name}" not in system and "{user_display_name}" not in system
    default = AntiRetreatFeature(path, None).system                     # 没设名字：用默认
    assert "AI" in default and "User" in default and "阿克" not in default
    llm = FakeLLM(QUIET)
    history = []
    for n in range(5):
        history += [{"role": "user", "content": f"旧{n}"}, {"role": "assistant", "content": f"答{n}"}]
    msgs = chat("当前时间：2026-11-01 10:00\n你是不是不想理我", history)
    asyncio.run(AntiRetreatFeature(path, llm).detect(msgs[-2]["content"], persona.conversation_turns(msgs)))
    body = json.loads(llm.calls[0]["user"])
    assert list(body) == ["recent_conversation_turns", "latest_user_message"]
    assert body["latest_user_message"] == "你是不是不想理我"                          # 时间行去掉
    assert [t["user_message"] for t in body["recent_conversation_turns"]] == ["旧2", "旧3", "旧4"]   # 最近 3 组
    tree = ast.parse(open(persona.__file__, encoding="utf-8").read())
    named = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
             and ("阿澈" in n.value or "小满" in n.value)}
    assert named <= {ast.get_docstring(tree, clean=False)}             # 除了文件头说明，代码和提示词里都不写死名字


def test_nudge_only_on_next_round_and_only_once(tmp_path):
    path, clock = db(tmp_path), Clock()
    llm = FakeLLM(SIGNAL)                                                # 只准备一次回复：带过之后在冷却里，不再问模型
    feature = AntiRetreatFeature(path, llm, clock=clock)

    async def scenario():
        assert await turn(feature, path, "main", 1, "算了，不想说了") == ""          # 这一轮判出来，不在这一轮带
        got = await turn(feature, path, "main", 2, "你根本不懂")
        assert got.startswith("〔仅你可见，不要复述〕上一轮可能带着真实的冲突") and "这一轮可能" not in got
        assert await turn(feature, path, "main", 3, "随便你") == ""                  # 带过一次就不再带
    asyncio.run(scenario())
    assert [c["purpose"] for c in llm.calls] == ["memory_anti_retreat"]
    sent = json.loads(llm.calls[0]["user"])
    assert sent["latest_user_message"] == "算了，不想说了"
    assert sent["recent_conversation_turns"][-1] == {"created_at": "", "user_message": "算了，不想说了",
                                                     "assistant_response": "嗯"}
    state = persona.retreat_state(path, "main", now=clock.t)
    assert state["last_round"] == 2 and state["pending_round"] is None and not state["running"]


def test_nudge_expires_after_ten_minutes_or_when_round_is_missed(tmp_path):
    path, clock = db(tmp_path), Clock()
    feature = AntiRetreatFeature(path, FakeLLM(SIGNAL, QUIET, SIGNAL), clock=clock)

    async def scenario():
        await turn(feature, path, "main", 1, "我累了")
        clock.t += 600                                                   # 10 分钟后才说下一句：作废
        assert await turn(feature, path, "main", 2, "你走吧") == ""
        await turn(feature, path, "main", 3, "好吧")                     # 判出来，待带的是第 4 轮
        got, receipt = await feature.prepare("main", 5, "x", chat("x"))  # 第 4 轮没来（比如那轮没字），第 5 轮不带
        assert got == "" and receipt == {}
        await asyncio.to_thread(feature.delivered, "main", 5, receipt)
        got, _ = await feature.prepare("main", 4, "y", chat("y"))
        assert got == ""                                                 # 过了那一轮就清掉了
    asyncio.run(scenario())


def test_cooldown_six_rounds_and_ten_minutes_after_delivery(tmp_path):
    path, clock = db(tmp_path), Clock()
    llm = FakeLLM(SIGNAL, QUIET, QUIET)
    feature = AntiRetreatFeature(path, llm, clock=clock)

    async def scenario():
        await turn(feature, path, "main", 1, "第1句")
        assert await turn(feature, path, "main", 2, "第2句") != ""      # 第 2 轮带了：last_round=2
        clock.t += 3600                                                  # 时间够了，轮数不够：3~6 轮都不判断
        for n in range(3, 7):
            await turn(feature, path, "main", n, f"第{n}句")
        assert len(llm.calls) == 1
        await turn(feature, path, "main", 7, "第7句")                   # 7+1-2=6：可以了
        assert len(llm.calls) == 2
        await turn(feature, path, "other", 1, "第1句")                   # 冷却按窗口算，别的窗口照常判断
        assert len(llm.calls) == 3
    asyncio.run(scenario())

    path2, clock2 = db(tmp_path / "b"), Clock()
    llm2 = FakeLLM(SIGNAL, QUIET)
    feature2 = AntiRetreatFeature(path2, llm2, clock=clock2)

    async def time_rule():
        await turn(feature2, path2, "main", 1, "第1句")
        await turn(feature2, path2, "main", 2, "第2句")                 # 带了，last_at=现在
        for n in range(3, 10):
            clock2.t += 60                                               # 第 7~9 轮轮数够了，但不到 10 分钟
            await turn(feature2, path2, "main", n, f"第{n}句")
        assert len(llm2.calls) == 1
        clock2.t += 600 - 7 * 60                                         # 正好 10 分钟
        await turn(feature2, path2, "main", 10, "第10句")
        assert len(llm2.calls) == 2
    asyncio.run(time_rule())


def test_detector_thresholds_same_as_legacy(tmp_path):
    replies = ['{"signal": true, "kind": "conflict", "confidence": 0.54}',
               '{"signal": true, "kind": "teasing", "confidence": 0.9}',
               '```json\n{"signal": "true", "kind": "Withdrawal", "confidence": 0.55}\n```', QUIET]
    feature = AntiRetreatFeature(db(tmp_path), FakeLLM(*replies))

    async def scenario():
        return [await feature.detect("别管我") for _ in replies] + [await feature.detect("当前时间：2026-11-01 10:00")]
    got = asyncio.run(scenario())
    assert [g["reason"] for g in got] == ["below_confidence", "invalid_kind", "triggered", "no_signal", "empty_user_message"]
    assert not any(g["triggered"] for g in got[:2] + got[3:])
    assert got[2]["kind"] == "withdrawal" and got[2]["nudge"] == persona.NUDGE_TEXT


def test_one_check_per_window_at_a_time_and_stale_result_dropped(tmp_path):
    path = db(tmp_path)
    gate = Gate(SIGNAL)
    feature = AntiRetreatFeature(path, gate, timeout=5)

    async def scenario():
        advance_round(path, "main", 1)
        first = asyncio.create_task(feature.after_reply("main", 1, "别管我", "好", chat("别管我")))
        await until(lambda: gate.calls)                                  # 第 1 轮正在判断
        await feature.after_reply("main", 1, "别管我", "好", chat("别管我"))   # 同一轮再来：不重复跑
        advance_round(path, "main", 2)                                   # 判断途中第 2 轮已经回完了
        await feature.after_reply("main", 2, "你听见没", "听见了", chat("你听见没"))   # 还在跑：不并发
        assert len(gate.calls) == 1
        gate.event.set()
        await first
        state = persona.retreat_state(path, "main")
        assert state["pending_round"] is None and state["last_check"]["reason"] == "stale"   # 赶不上第 2 轮：作废
        assert not state["running"]
        await feature.after_reply("main", 1, "别管我", "好", chat("别管我"))   # 跑完了，同一轮也不再判断
        assert len(gate.calls) == 1
        got, _ = await feature.prepare("main", 3, "x", chat("x"))
        assert got == ""
        await feature.after_reply("main", 3, "我走了", "等等", chat("我走了"))   # 跑完了，下一轮照常判断
        assert len(gate.calls) == 2
    asyncio.run(scenario())


def test_model_errors_are_only_logged(tmp_path, caplog):
    path, clock = db(tmp_path), Clock()
    retreat = AntiRetreatFeature(path, FakeLLM(LLMError("超时"), "不是 JSON"), clock=clock)
    hang = AntiRetreatFeature(path, Gate(), timeout=0.05, clock=clock)  # 模型一直不回：4 秒（这里 0.05）就放弃

    async def scenario():
        await turn(retreat, path, "main", 1, "第1句")
        await turn(retreat, path, "main", 2, "第2句")
        await turn(hang, path, "w2", 1, "第1句")
    asyncio.run(scenario())
    main = persona.retreat_state(path, "main", now=clock.t)
    assert main["last_check"]["reason"] == "malformed_json" and main["pending_round"] is None
    w2 = persona.retreat_state(path, "w2", now=clock.t)
    assert w2["last_check"]["reason"] == "detector_error" and not w2["running"]
    assert "TimeoutError" in hang.health()["anti_retreat_last_error"]
    assert retreat.health()["anti_retreat"] == "on"
    assert AntiRetreatFeature(path, None).health()["anti_retreat"].startswith("off")
    assert "防撤退判断失败" in caplog.text


def test_reroll_of_the_flagged_turn_keeps_nudge_for_the_real_next_turn(tmp_path):
    path, clock = db(tmp_path), Clock()
    llm = FakeLLM(SIGNAL)
    feature = AntiRetreatFeature(path, llm, clock=clock)

    async def scenario():
        await turn(feature, path, "main", 1, "我们是不是该冷静一下")
        assert await turn(feature, path, "main", 2, "我们是不是该冷静一下", "换个回法") == ""   # 重 roll 同一句
        got = await turn(feature, path, "main", 3, "你说话啊", history=[
            {"role": "user", "content": "我们是不是该冷静一下"}, {"role": "assistant", "content": "换个回法"}])
        assert got.startswith("〔仅你可见")                              # 真正的下一句才带
    asyncio.run(scenario())
    assert len(llm.calls) == 1
    assert persona.retreat_state(path, "main", now=clock.t)["last_round"] == 3


def test_recall_hooks_carry_nudge_after_cards(tmp_path):
    tools = make(tmp_path)
    persona.init(tools.path)
    retreat = AntiRetreatFeature(tools.path, FakeLLM(SIGNAL))
    hooks = RecallHooks(tools.path, tools, features=[retreat])
    ctx = context_from_headers("main", None)

    async def scenario():
        sent, history = [], []
        for text in ("下雨那天", "你还在吗", "嗯"):
            msgs = chat(text, history)
            sent.append(await hooks.before(ctx, msgs))
            await hooks.after(ctx, msgs, {"role": "assistant", "content": "我在"})
            await asyncio.gather(*hooks.background)
            history += [{"role": "user", "content": text}, {"role": "assistant", "content": "我在"}]
        return sent
    sent = asyncio.run(scenario())
    users = [s[-2]["content"] for s in sent]
    assert "〔仅你可见" not in users[0] and "〔仅你可见" not in users[2]
    assert "[typed_memory ref=scene:scene_a]" in users[0]
    assert users[1].index("<weimian_live_context>") < users[1].index("〔仅你可见，不要复述〕上一轮可能") \
        < users[1].index("Current user message:")
    assert persona.retreat_state(tools.path, "main")["last_round"] == 2
