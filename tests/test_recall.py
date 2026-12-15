"""自动召回：找候选、门槛、冷却、卡片格式（recall.py）。不联网、不花钱。"""
import asyncio

from weimian_memory import store, vectors
from weimian_memory.recall import Policy, clean, current_turn, dates, excerpt, pool, ranked, recall
from tests.tool_helpers import make


class FixedEmbedder:
    """不管问什么都给同一个向量。"""
    model = "fixed"

    def __init__(self, values):
        self.v, self.calls = vectors.normalize(values), 0

    async def embed(self, texts, *, query):
        self.calls += 1
        return [self.v for _ in texts]


class CountingReranker:
    """含 key 的给 high 分，其余 low 分。"""
    model = "count"

    def __init__(self, scores: dict[str, float], low: float = 0.0):
        self.scores, self.low, self.calls = scores, low, 0

    async def score(self, query, documents):
        self.calls += 1
        return [next((s for k, s in self.scores.items() if k in d), self.low) for d in documents]


def run(tools, query, cooldown=(), policy=Policy()):
    return asyncio.run(recall(tools.path, tools.index, tools.embedder, tools.reranker, query, set(cooldown), policy))


# ---------- 本轮用户话 ----------

def test_clean_removes_attachments_and_injected_blocks():
    text = ("<weimian_live_context>\n旧卡片\n</weimian_live_context>\n\nCurrent user message:\n"
            "看这张[附件:a.png](/api/attachments/0123456789abcdef0123456789abcdef?name=a.png)\n"
            "【当前电量】\n80%\n【聊天】\n还记得吗\n<weimian_current_time>\n时间\n</weimian_current_time>")
    assert clean(text) == "看这张\n\n【聊天】\n还记得吗"
    assert clean("【系统提示：x】在吗") == "在吗"


def test_current_turn_skips_trailing_system_and_stops_at_tools():
    msgs = [{"role": "system", "content": "人设"}, {"role": "user", "content": "下雨了"},
            {"role": "system", "content": "时间", "_weimian_runtime_context": True}]
    assert current_turn(msgs) == (1, "下雨了")
    tool_round = msgs + [{"role": "assistant", "tool_calls": [{"id": "c"}]}, {"role": "tool", "content": "x"}]
    assert current_turn(tool_round) is None
    only_image = [{"role": "user", "content": "[附件:a.png](/api/attachments/x?name=a.png)"}]
    assert current_turn(only_image) == (0, "")          # 是新的一轮，只是没字可查
    parts = [{"role": "user", "content": [{"type": "text", "text": "看"}, {"type": "image_url", "image_url": {}}]}]
    assert current_turn(parts) == (0, "看")


# ---------- 排序、候选、卡片（纯函数） ----------

def test_ranked_freshness_breaks_ties_and_recent_words_weigh_more():
    body = {"old": (0.60, 0), "new": (0.60, 0), "far": (0.70, 0)}
    catalog = {"old": {"kind": "scene", "ts": 1.0}, "new": {"kind": "scene", "ts": 3.0},
               "far": {"kind": "scene", "ts": 2.0}}
    assert [r[0] for r in ranked(body, catalog, "那件事", Policy())] == ["far", "new", "old"]
    body["far"] = (0.62, 0)   # 差 0.02：平时（新的 +0.015）追不上，问"最近"（+0.05）能追上
    assert [r[0] for r in ranked(body, catalog, "那件事", Policy())][0] == "far"
    assert [r[0] for r in ranked(body, catalog, "最近那件事", Policy())][0] == "new"


def test_pool_floor_all_and_capped_expansion():
    scores = [0.90, 0.85, 0.80, 0.75, 0.70, 0.65, 0.60, 0.55, 0.50, 0.45, 0.40, 0.35]
    order = [(f"s{i}", v, 0) for i, v in enumerate(scores)]
    kinds = {f"s{i}": "scene" for i in range(12)} | {"e9": "event"}
    order.append(("e9", 0.2, 0))
    got = pool(order, {}, [], kinds, Policy())
    assert [m for m, _ in got] == [f"s{i}" for i in range(9)]           # 只有 ≥0.50 的
    loose = pool(order, {}, [], kinds, Policy(floor_all=False))
    assert [m for m, _ in loose][:6] == [f"s{i}" for i in range(6)] and len(loose) == 9   # 前 6 名不看门槛
    cue = {f"s{i}": 0.9 for i in range(9, 12)} | {"s1": 0.9}
    expanded = pool(order, cue, ["e9"], kinds, Policy(floor_all=False, pool=8))
    assert [why for m, why in expanded if m in ("s9", "s10", "s11")] == []                # 名额满了不补
    expanded = pool(order, cue, ["e9"], kinds, Policy(floor_all=False, expansion=2))
    assert [(m, why) for m, why in expanded if why != "vector_top" and why != "vector_floor"] == \
        [("s9", "cue"), ("s10", "cue"), ("e9", "keyword")]             # cue 最多 2 条（这里设 2），关键词只给 Event


def test_excerpt_follows_the_matching_passage():
    text = "开头。" * 400 + "就是这一段要找的话。" + "结尾。" * 100
    short = excerpt("一行\n两行", None, 1200)
    assert short == "一行 两行"
    cut = excerpt(text, "就是这一段要找的话。", 300)
    assert cut.startswith("...") and "就是这一段要找的话" in cut and cut.endswith("...")
    assert excerpt(text, None, 300).startswith("开头") and len(excerpt(text, None, 300)) == 303
    assert excerpt("[[scene:x|那次下雨]]和[[伞]]", None, 100) == "那次下雨和伞"


def test_dates_lines_like_legacy():
    event = {"kind": "event", "date": "2026-10-30", "created_at": "t",
             "extra": '{"source_started_at":"2026-10-30T08:00:00+00:00","local_end_date":"2026-10-30"}'}
    assert dates(event) == {"date": "2026-10-30", "end_date": "2026-10-30", "date_basis": "source_messages",
                            "started_at": "2026-10-30T08:00:00+00:00", "timezone": "Asia/Shanghai"}
    scene = {"kind": "scene", "date": "", "created_at": "2026-10-01T00:00:00+00:00", "extra": "{}"}
    assert dates(scene) == {"recorded_at": "2026-10-01T00:00:00+00:00"}


# ---------- 整条流程（假数据） ----------

def test_recall_matches_and_renders_card(tmp_path):
    tools = make(tmp_path)
    out = run(tools, "下雨那天")
    assert out.status == "matched" and out.selected == ["scene:scene_a"]
    from datetime import date
    from weimian_memory import store, when
    ago = when.ago("2026-09-01", date.fromisoformat(store.today()))
    assert out.context.startswith("[typed_memory ref=scene:scene_a]\ntitle: 下雨那天\ndate: 2026-09-01\n"
                                  f"date_basis: memory_date\nago: {ago}\n可能是你的相关记忆，若无关可忽略\ntext: |\n  我们在楼下躲雨。\n"
                                  "[/typed_memory]")
    assert "后来买了伞" not in out.context                 # 评论/后续小节不进卡片（和向量、重排一样）
    assert "read_memory_bucket" in out.context
    reasons = {p["id"]: p["why"] for p in out.detail["pool"]}
    assert reasons == {"scene_a": "vector_top", "scene_self": "related"}   # 关联的给一次机会，重排没过
    assert out.detail["passed"] == ["scene:scene_a"]


def test_small_talk_below_floor_skips_rerank(tmp_path):
    tools = make(tmp_path)
    tools.embedder, tools.reranker = FixedEmbedder([-0.6, 0.4, 0.4, 0.4]), CountingReranker({})
    out = run(tools, "晚安")
    assert out.status == "no_match" and out.detail["pool"] == [] and tools.reranker.calls == 0
    loose = run(tools, "晚安", policy=Policy(floor_all=False))   # 前 6 名不设门槛就会去重排
    assert loose.status == "no_match" and tools.reranker.calls == 1 and len(loose.detail["pool"]) >= 2


def test_only_active_scenes_are_recalled(tmp_path):
    """11-22 去掉事件层：旧 Event 迁成了待处理的稿，召回只看 Scene；过时的自动召回不带（主动搜得到）。"""
    tools = make(tmp_path)
    assert all(m.startswith("scene:") for m in run(tools, "事件").selected)
    with store.transaction(tools.path) as conn:
        conn.execute("UPDATE memories SET status='outdated' WHERE id='scene_a'")
    assert run(tools, "下雨那天").status == "no_match"


def test_cooldown_holds_winner_without_backfill(tmp_path):
    tools = make(tmp_path)
    tools.reranker = CountingReranker({"下雨那天": 0.95, "我是谁": Policy().threshold + 0.05})
    both = run(tools, "下雨那天")
    assert both.selected == ["scene:scene_a", "scene:scene_self"]
    one = run(tools, "下雨那天", policy=Policy(max_cards=1), cooldown={"scene:scene_a"})
    assert one.status == "no_match" and one.detail["cooldown"] == ["scene:scene_a"]   # 不拿第二名补


def test_rerank_threshold(tmp_path):
    tools = make(tmp_path)
    t = Policy().threshold
    tools.reranker = CountingReranker({"下雨那天": round(t - 0.01, 2)})
    assert run(tools, "下雨那天", policy=Policy(literal=0)).status == "no_match"   # 字面命中另有放宽门槛，见 test_said_search
    tools.reranker = CountingReranker({"下雨那天": t})
    assert run(tools, "下雨那天").status == "matched"


def test_off_without_models(tmp_path):
    tools = make(tmp_path, embedder=False)
    assert run(tools, "下雨那天").status == "off"


def test_rerank_query_swaps_possessives_like_legacy(tmp_path):
    from weimian_memory.recall import rerank_query
    names = {"ai_name": "阿澈", "user_name": "小满"}
    assert rerank_query("你的测试结果和我的一样吗", names) == "阿澈的测试结果和小满的一样吗"
    assert rerank_query("她说“你的猫”，我自己的事，迷你的", names) == "她说“你的猫”，我自己的事，迷你的"
    assert rerank_query("你的", {}) == "你的" and rerank_query("你的", {"ai_name": "AI"}) == "你的"
    tools = make(tmp_path)
    asyncio.run(recall(tools.path, tools.index, tools.embedder, tools.reranker, "下雨那天你的伞", set(), names=names))
    assert tools.reranker.calls[-1][0] == "下雨那天阿澈的伞"                       # 重排用换过的
    assert tools.embedder.calls[-1] == (["下雨那天你的伞"], True)                  # 向量用原话


def test_exclude_hides_memories_written_later(tmp_path):
    tools = make(tmp_path)
    out = asyncio.run(recall(tools.path, tools.index, tools.embedder, tools.reranker, "下雨那天", set(),
                             exclude=frozenset({"scene_a"})))
    assert out.status == "no_match" and "scene_a" not in {p["id"] for p in out.detail["pool"]}


def test_too_long_query_is_skipped_without_model_calls(tmp_path):
    tools = make(tmp_path)
    out = run(tools, "唤醒" * 7000)
    assert out.status == "skipped" and out.detail["route"]["reason"] == "too_long" and tools.embedder.calls == []


def test_http_embedder_truncates_like_legacy():
    import httpx
    seen = []

    def reply(request):
        body = __import__("json").loads(request.content)
        seen.extend(body["input"])
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [1.0, 0.0]} for i in range(len(body["input"]))]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            e = vectors.HttpEmbedder("https://x/v1", "m", "k", client=client)
            await e.embed(["问" * 20000], query=True)
            await e.embed(["文" * 20000], query=False)
    asyncio.run(go())
    assert [len(x) for x in seen] == [vectors.MAX_EMBED_CHARS, vectors.MAX_EMBED_CHARS]
    assert seen[0].startswith("Instruct: ")


def test_said_lines_picks_her_own_words_from_the_time_of_the_memory(tmp_path):
    """召回卡片带她当时的原话：取这条记忆绑的原话那段时间里她说的（包括没被绑上的连发），挑和问题沾边的，按先后。"""
    from weimian_memory import recall as rc, store
    db = tmp_path / "m.sqlite3"
    store.init(db)
    with store.transaction(db) as conn:
        conn.execute("INSERT INTO memories (id, kind, status, title, body, date, importance, revision, origin, extra, created_at, updated_at) "
                     "VALUES ('e1','event','active','饺子','正文','2026-11-06',3,1,'organize','{}','x','x')")
        conn.execute("INSERT INTO memories (id, kind, status, title, body, date, importance, revision, origin, extra, created_at, updated_at, source_event_id) "
                     "VALUES ('s1','scene','active','饺子','正文','2026-11-06',3,1,'promote','{}','x','x','e1')")
        said = [(100, "user", "饺子5.5了，上周还是四块多"), (101, "assistant", "杀熟"), (102, "user", "等了半个钟头"),
                (103, "user", "嗯"), (104, "user", "[附件:a.png](/api/attachments/0123456789abcdef0123456789abcdef?name=a.png)"),
                (9000, "user", "第二天的话")]
        for n, (ts, role, text) in enumerate(said, 1):
            conn.execute("INSERT INTO raw_messages (id, session, role, text, at, ts, source, message_id, extra) "
                         "VALUES (?,?,?,?,?,?,?,?,'{}')", (n, "main", role, text, "x", ts, "t", f"k{n}"))
        for n in (1, 2):
            conn.execute("INSERT INTO evidence (id, memory_id, role, text, at, ts, session, message_id, raw_id, active) "
                         "VALUES (?,?,?,?,?,?,?,?,?,1)", (f"v{n}", "s1", said[n - 1][1], said[n - 1][2], "x", said[n - 1][0] + 4 * (n - 1), "main", f"k{n}", n))
    with store.reading(db) as conn:
        rows = {r["id"]: r for r in conn.execute("SELECT * FROM memories")}
        got = rc.said_lines(conn, rows["s1"], "饺子多少钱")
        assert got[0] == "她：饺子5.5了，上周还是四块多" and "她：等了半个钟头" in got and "她：第二天的话" not in got
        assert "你：杀熟" in got                                     # 两个人的话都带
        assert got.index("你：杀熟") == 1                            # 按先后排
    card = rc.render([{"ref": "scene:s1", "title": "饺子", "dates": {}, "text": "正文", "said": got}])
    assert "original_words" in card and "  - 她：饺子5.5了，上周还是四块多" in card


# ---------- 拼了前文的查询（t5w 方案 A） ----------

from weimian_memory.recall import context_query  # noqa: E402


def _u(t):
    return dict(role="user", content=t)


def _a(t, **kw):
    return dict(role="assistant", content=t, **kw)


def _sys(t, **kw):
    return dict(role="system", content=t, **kw)


def test_context_query_no_history_is_exactly_her_line():
    msgs = [_sys("人设"), _u("下雨了"), _sys("时间", _weimian_runtime_context=True)]
    assert context_query(msgs, 1) == "下雨了"


def test_context_query_joins_unanswered_burst():
    msgs = [_sys("人设"), _u("上次那家店"), _u("[附件:a.png](/api/attachments/x?name=a.png)"), _u("好吃吗")]
    assert context_query(msgs, 3) == "上次那家店\n好吃吗"          # 只有图片没字的那条不占位


def test_context_query_takes_only_last_round():
    msgs = [_u("很早以前"), _a("老回复"), _u("去吃火锅了"), _a("好吃吗？"), _u("还行")]
    assert context_query(msgs, 4) == "去吃火锅了\n好吃吗？\n还行"


def test_context_query_skips_tool_rounds_and_inner_voice():
    msgs = [_u("帮我查下天气"), _a("", tool_calls=[dict(id="c")]), dict(role="tool", content="晴 25 度"),
            _a("<inner_voice>她要出门</inner_voice>今天晴天"), _u("那穿什么")]
    assert context_query(msgs, 4) == "帮我查下天气\n今天晴天\n那穿什么"


def test_context_query_strips_injected_cards_from_history():
    old = ("<weimian_live_context>\n旧卡片\n</weimian_live_context>\n\nCurrent user message:\n去吃火锅了"
           "\n\n<weimian_current_time>\n时间\n</weimian_current_time>")
    msgs = [_u(old), _a("好吃吗"), _u("还行")]
    assert context_query(msgs, 2) == "去吃火锅了\n好吃吗\n还行"


def test_context_query_limit_keeps_her_line_and_recent_tail():
    msgs = [_u("她上一句"), _a("前" * 50 + "阿澈结尾"), _u("她这条")]
    got = context_query(msgs, 2, limit=20)
    assert len(got) <= 20 and got.endswith("\n她这条") and "阿澈结尾" in got and "她上一句" not in got
    assert context_query(msgs, 2) == "她上一句\n" + "前" * 50 + "阿澈结尾\n她这条"   # 800 字放得下就全带
    long = [_a("前文"), _u("长" * 900)]
    assert context_query(long, 1) == "长" * 900                       # 她这条本身超长：整句保留、不带前文


class _Recording:
    def __init__(self, inner):
        self.inner, self.model, self.texts, self.asked = inner, inner.model, [], []

    async def embed(self, texts, *, query):
        self.texts.append(list(texts))
        return await self.inner.embed(texts, query=query)

    async def score(self, query, documents):
        self.asked.append(query)
        return await self.inner.score(query, documents)


OLD = Policy(split_context=False, trivial=False)     # t5w 拼长查询（t5z 起是开关，评测对照、回滚用）


def _run_search(tools, query, search, routes=None):
    return asyncio.run(recall(tools.path, tools.index, tools.embedder, tools.reranker, query, set(), OLD,
                              routes, search=search))


def test_recall_uses_context_for_vectors_and_rerank(tmp_path):
    tools = make(tmp_path)
    tools.embedder, tools.reranker = _Recording(tools.embedder), _Recording(tools.reranker)
    out = _run_search(tools, "下雨那天", "前面聊的\n下雨那天")
    assert tools.embedder.texts == [["下雨那天", "前面聊的\n下雨那天"]]     # 一次请求两条
    assert tools.reranker.asked == ["前面聊的\n下雨那天"]
    assert out.detail["search_chars"] == len("前面聊的\n下雨那天")


def test_recall_without_context_is_unchanged(tmp_path):
    tools = make(tmp_path)
    plain = run(tools, "下雨那天")
    tools.embedder, tools.reranker = _Recording(tools.embedder), _Recording(tools.reranker)
    same = _run_search(tools, "下雨那天", "下雨那天")
    assert tools.embedder.texts == [["下雨那天"]] and tools.reranker.asked == ["下雨那天"]
    assert same.selected == plain.selected and "search_chars" not in same.detail


# ---------- t5z：她的话和前文分开查（t5y 吸收清单 1~5） ----------
from weimian_memory.recall import best_of, context_parts, context_query, her_lines, is_trivial  # noqa: E402


def _run_split(tools, query, burst=(), context="", routes=None, policy=Policy()):
    return asyncio.run(recall(tools.path, tools.index, tools.embedder, tools.reranker, query, set(), policy,
                              routes, burst=tuple(burst), context=context))


def test_rerank_asks_only_her_words(tmp_path):                   # 清单 2
    tools = make(tmp_path)
    tools.embedder, tools.reranker = _Recording(tools.embedder), _Recording(tools.reranker)
    _run_split(tools, "下雨那天", context="她上一句\n阿澈上一句")
    _run_split(tools, "下雨那天", burst=["打雷了"], context="阿澈上一句")
    assert tools.reranker.asked == ["下雨那天", "打雷了\n下雨那天"]
    assert tools.embedder.texts == [["下雨那天", "她上一句\n阿澈上一句"],
                                    ["打雷了", "下雨那天", "打雷了\n下雨那天", "阿澈上一句"]]   # 都是一次请求


class _StubIndex:
    def __init__(self, table):
        self.table = table

    def best(self, v):
        return self.table[v]


def test_best_of_takes_max_and_discounts_context():              # 清单 3、4
    idx = _StubIndex({"a": ({"m1": (0.6, 0), "m2": (0.3, 1)}, {"m1": 0.5}),
                      "b": ({"m2": (0.7, 2)}, {}),
                      "ctx": ({"m1": (0.9, 0), "m3": (0.8, 0)}, {"m3": 0.9})})
    body, cue = best_of(idx, ["a", "b"], "ctx", 0.5)
    assert body == {"m1": (0.6, 0), "m2": (0.7, 2), "m3": (0.4, 0)}
    assert cue == {"m1": 0.5, "m3": 0.45}
    assert best_of(idx, ["a"], "ctx", 0.0) == idx.table["a"]          # 折扣 0 = 不用前文那一路


def test_her_lines_each_burst_line_alone():                      # 清单 4
    assert her_lines("好吃吗", [], 10) == ["好吃吗"]
    assert her_lines("好吃吗", ["上次那家店", "！", "上次那家店", "好吃吗"], 10) == ["上次那家店", "好吃吗"]
    assert her_lines("嗯", ["啊"], 10) == ["嗯"]               # 她这条再短也在；前面不到 2 字的不查
    many = [f"第{i}条" for i in range(15)]
    assert her_lines("最后", many, 10) == [*many[-9:], "最后"]


def test_trivial_words_skip_before_any_model_call(tmp_path):     # 清单 5
    for t in ("嗯嗯", "好的～", "哈哈哈", "？", "OK", "收到！"):
        assert is_trivial(t), t
    for t in ("外公", "好吃吗", "嗯那个店", "晚安", "好的那就上次那家"):
        assert not is_trivial(t), t
    tools = make(tmp_path)
    out = _run_split(tools, "嗯嗯")
    assert out.status == "skipped" and out.detail["route"]["reason"] == "trivial" and tools.embedder.calls == []
    assert _run_split(tools, "嗯嗯", burst=["下雨那天打雷"]).status != "skipped"   # 连发里有正经话照常查
    assert _run_split(tools, "嗯嗯", policy=OLD).status != "skipped"              # 开关关了和 t5w 一样


def test_context_parts_strips_thinking_keeps_voice():
    msgs = [_u("她上一句"), _a("<thinking>想想</thinking><voice>早呀</voice>昨晚睡得好吗"), _u("上次那家"), _u("早上好")]
    assert context_parts(msgs, 3) == (["上次那家"], ["她上一句", "早呀昨晚睡得好吗"])
    half = [_u("前"), _a("只剩半截的思考</thinking>正文"), _u("嗯")]
    assert context_parts(half, 2) == ([], ["前", "正文"])
    assert context_query(msgs, 3) == "她上一句\n早呀昨晚睡得好吗\n上次那家\n早上好"


def test_context_discount_default_is_0_7():                        # t60：t5z 对照后定 0.7
    from weimian_memory.recall import Policy
    assert Policy().context_discount == 0.7


class _Routes:
    """第一次（她这条）判闲聊；第二次（带前文）按 wide 给。"""
    def __init__(self, wide):
        self.wide, self.calls = wide, 0

    def decide(self, v):
        self.calls += 1
        return dict(action="skip", reason="small_talk") if self.calls == 1 else dict(self.wide)


def test_short_line_saved_by_context_is_not_skipped(tmp_path):
    tools = make(tmp_path)
    out = _run_search(tools, "好吃吗", "下雨那天\n好吃吗", _Routes(dict(action="recall", route="x", score=0.9)))
    assert out.status != "skipped" and out.detail["route"]["own"]["action"] == "skip"


def test_small_talk_with_small_talk_context_still_skips(tmp_path):
    tools = make(tmp_path)
    out = _run_search(tools, "晚安", "睡吧\n晚安", _Routes(dict(action="skip", reason="small_talk")))
    assert out.status == "skipped"
    no_ctx = _Routes(dict(action="recall"))
    assert _run_search(tools, "晚安", "", no_ctx).status == "skipped" and no_ctx.calls == 1   # 没前文只判一次


class _AlwaysSkip:
    def __init__(self):
        self.calls = 0

    def decide(self, v):
        self.calls += 1
        return dict(action="skip", reason="small_talk")


def test_chitchat_judged_on_her_words_only(tmp_path):            # 清单 1
    tools = make(tmp_path)
    r = _AlwaysSkip()
    assert _run_split(tools, "晚安", context="下雨那天打雷\n还记得", routes=r).status == "skipped" and r.calls == 1
    out = _run_split(tools, "那个好吃吗", context="下雨那天去吃火锅", routes=_AlwaysSkip())
    assert out.status != "skipped" and out.detail["route"]["reason"] == "refers_back"
    assert out.detail["route"]["own"]["action"] == "skip"
    assert _run_split(tools, "那个好吃吗", routes=_AlwaysSkip()).status == "skipped"   # 没前文就没得指
