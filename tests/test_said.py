import asyncio
from datetime import datetime, timedelta

import pytest

from weimian_memory import said, store
from weimian_memory.llm import FakeLLM
from weimian_memory.scheduler import BEIJING
from weimian_memory.web.data import detail
from weimian_memory.web.pages import Ctx, detail as render_detail
from weimian_memory.web.render import Names
from tests.memory_page_demo import MAIN, build, raw


@pytest.mark.parametrize("text, expected", [
    ("[12, 15]", [12, 15]),
    ("```json\n[12, 15]\n```", [12, 15]),
    ("结果如下：\n[12, 15]", [12, 15]),
    ("\ufeff[]", []),
    ("候选有 [1, 3]，不采用。\nFINAL_SPAN= [12, 15]", [12, 15]),
    ("FINAL_SPAN=[]", []),
])
def test_parse_span_extracts_one_json_array(text, expected):
    assert said.parse_span(text) == expected


def test_parse_span_rejects_ambiguous_or_non_array():
    with pytest.raises(ValueError):
        said.parse_span("[12, 15] and [20, 21]")
    with pytest.raises(ValueError):
        said.parse_span("没有明确范围")
    with pytest.raises(ValueError):
        said.parse_span("无法确认，例如 [12, 15]，不要使用。")
    for bad in ("FINAL_SPAN=[]\n还有说明", "FINAL_SPAN=[]\nFINAL_SPAN=[1,2]", "FINAL_SPAN=[1,"):
        with pytest.raises(ValueError):
            said.parse_span(bad)


def test_scene_source_includes_unbound_middle_message(tmp_path):
    db = build(tmp_path / "memory.db")
    with store.transaction(db) as conn:
        first = conn.execute("SELECT min(ts) FROM evidence WHERE memory_id='e_bday_ev'").fetchone()[0]
        middle = datetime.fromtimestamp(first + 30, BEIJING)
        raw(conn, MAIN, "assistant", "还有一句。<script>", middle)
        raw(conn, "other", "user", "别的会话", middle)
    data = detail(db, "s_birthday")
    assert "quotes" not in data
    assert [item["text"] for item in data["evidence"]] == ["生日快乐，第一个说的", "还有一句。<script>", "你居然卡点！"]
    html = render_detail(Ctx(Names("助手", "用户")), data)
    assert "<b>助手</b>" in html and "<b>用户</b>" in html
    assert "还有一句。&lt;script&gt;" in html and "还有一句。<script>" not in html


def test_backfill_reuses_only_exact_chat_text(tmp_path):
    db = build(tmp_path / "memory.db")
    start = datetime(2026, 1, 2, 0, 0, tzinfo=BEIJING)
    with store.transaction(db) as conn:
        conn.execute("UPDATE memories SET status='archived' WHERE kind='scene' AND id<>'s_noodle'")
        conn.execute("UPDATE memories SET date='2026-01-02' WHERE id='s_noodle'")
        raw(conn, MAIN, "user", "昨天的消息", start - timedelta(seconds=1))
        first = raw(conn, MAIN, "user", "原文  有两个空格", start)
        raw(conn, "other", "assistant", "别的会话", start)
        last = raw(conn, MAIN, "assistant", "原样\n换行", start + timedelta(seconds=10))
    bad_model = FakeLLM(f"[{first}, {last+1}]")
    assert asyncio.run(said.backfill(db, bad_model, [MAIN]))['invalid'] == 1
    with store.transaction(db) as conn:
        conn.execute("UPDATE meta SET value='0' WHERE key='said_retry:s_noodle'")
    assert not detail(db, "s_noodle")["evidence"]
    model = FakeLLM(f"[{first}, {last}]")
    assert asyncio.run(said.backfill(db, model, [MAIN])) == {"days": 1, "bound": 1, "invalid": 0}
    assert [item["text"] for item in detail(db, "s_noodle")["evidence"]] == ["原文  有两个空格", "原样\n换行"]
    assert asyncio.run(said.backfill(db, model, [MAIN]))["bound"] == 0
    call = model.calls[0]
    assert len(model.calls) == 1 and "原文  有两个空格" in call["cached_prefix"] and "昨天的消息" not in call["cached_prefix"]
    assert "原文" not in call["user"] and "s_noodle" not in call["cached_prefix"]   # 记忆不在共用前缀里


def test_backfill_prioritizes_days_with_chat(tmp_path):
    db = build(tmp_path / "memory.db")
    with store.transaction(db) as conn:
        conn.execute("UPDATE memories SET status='active',date='2020-01-01',pinned=0 WHERE kind='scene' AND id<>'s_noodle'")
        assert conn.execute("SELECT count(*) FROM memories WHERE kind='scene' AND date='2020-01-01' AND source_event_id IS NULL").fetchone()[0] > 8
        conn.execute("UPDATE memories SET date='2026-01-01' WHERE id='s_noodle'")
        conn.execute("INSERT INTO raw_messages(session,role,text,at,ts) VALUES (?,?,?,?,?)",
                     (MAIN, "user", "原话在今天", "2026-01-01", 1767196800))
        conn.execute("INSERT INTO raw_messages(session,role,text,at,ts) VALUES (?,?,?,?,?)",
                     (MAIN, "assistant", "我记得", "2026-01-01", 1767196801))
    model = FakeLLM("FINAL_SPAN=[]")
    result = asyncio.run(said.backfill(db, model, [MAIN]))
    assert result["days"] == 1 and result["invalid"] == 0 and len(model.calls) == 1


def test_invalid_model_format_does_not_abort_batch(tmp_path):
    db = build(tmp_path / "memory.db")
    with store.transaction(db) as conn:
        conn.execute("UPDATE memories SET status='archived' WHERE kind='scene' AND id NOT IN ('s_noodle','s_rain')")
        conn.execute("UPDATE memories SET date='2026-01-02' WHERE id IN ('s_noodle','s_rain')")
        raw(conn, MAIN, "user", "原话", datetime(2026,1,2,12,tzinfo=BEIJING))
    model = FakeLLM("解释里有 [1, 1] 但没有最终标记", "FINAL_SPAN=[]")
    result = asyncio.run(said.backfill(db, model, [MAIN]))
    assert result["invalid"] == 1 and len(model.calls) == 2
    with store.reading(db) as conn:
        assert [row[0] for row in conn.execute('SELECT scene_id FROM said_scan')] == ['s_rain']
        assert conn.execute("SELECT 1 FROM meta WHERE key='said_retry:s_noodle'").fetchone()



def test_speaker_filter_counts_chat_evidence_not_only_old_quotes(tmp_path):
    from weimian_memory import search
    db = build(tmp_path / "memory.db")
    with store.transaction(db) as conn:
        conn.execute("DELETE FROM quotes WHERE memory_id='s_noodle'")
        conn.execute("DELETE FROM evidence WHERE memory_id='s_noodle'")
        before = search.allowed(conn, search.Filters(kinds=("scene",), speaker="assistant"))
        conn.execute("INSERT INTO evidence(id,memory_id,role,text) VALUES ('said:x','s_noodle','assistant','好')")
        after = search.allowed(conn, search.Filters(kinds=("scene",), speaker="assistant"))
    assert "s_noodle" not in before and "s_noodle" in after


def test_cached_prefix_gets_one_breakpoint_only_on_cacheable_anthropic_models(tmp_path, monkeypatch):
    import dataclasses
    from weimian_memory import llm, upstream, usage
    from weimian_memory.models import Model
    seen = []

    async def fake_complete(client, model, payload, *, default_max_tokens):
        seen.append(upstream.build_request(model, payload, default_max_tokens=default_max_tokens)[2])
        return type("R", (), {"usage": {}, "body": {"choices": [{"message": {"content": "[]"}}]}})()

    monkeypatch.setattr(upstream, "complete", fake_complete)
    usage.init(tmp_path / "u.db")
    base = Model(name="m", protocol="anthropic", base_url="https://x/v1", model="m", api_key="k", prompt_cache="explicit")
    for target in (base, dataclasses.replace(base, prompt_cache=""), dataclasses.replace(base, protocol="openai")):
        asyncio.run(llm.GatewayLLM(tmp_path / "u.db", target, waits=()).complete("t", "sys", "记忆", cached_prefix="聊天"))
    cached, plain, openai = seen
    blocks = cached["messages"][0]["content"]
    assert [b["text"] for b in blocks] == ["聊天", "记忆"] and blocks[0]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in blocks[1] and all("_cache" not in b for b in blocks)
    assert "cache_control" not in str(plain) and plain["messages"][0]["content"][0]["text"] == "聊天\n\n记忆"
    assert openai["messages"][1]["content"] == "聊天\n\n记忆"
