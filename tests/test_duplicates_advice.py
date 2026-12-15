"""t5t1：整理模型先看过的重复对（库旁 dup-advice.json）排在 memory_stats view=duplicates 最前面，
附两边全文、建议和理由；只改展示不改记忆；阿澈处理掉就不再出现。"""
import json

from weimian_memory import store
from weimian_memory.duplicates import suggestion
from tests.tool_helpers import call, make

ADVICE = [{"n": 1, "a": "scene_a", "b": "scene_new", "verdict": "merge", "keep": "A", "relation": None,
           "reason": "同一天同一件事，A 更全", "raw": "x", "usage": {}}]


def _setup(tools, advice):
    with store.transaction(tools.path) as conn:
        conn.executemany("INSERT INTO duplicate_pairs (a, b, score, status, found_at, note) VALUES (?,?,?,'open','t',?)",
                         [("scene_a", "scene_self", 0.95, ""), ("scene_a", "scene_new", 0.70, "可能冲突：年龄：5岁 和 7岁")])
    if advice is not None:
        (tools.path.parent / "dup-advice.json").write_text(json.dumps(advice, ensure_ascii=False), encoding="utf-8")


def _snapshot(path):
    with store.reading(path) as conn:
        return ([tuple(r) for r in conn.execute("SELECT * FROM memories ORDER BY id")],
                [tuple(r) for r in conn.execute("SELECT * FROM duplicate_pairs ORDER BY a, b")])


def test_advised_pairs_come_first_with_bodies_and_reason(tmp_path):
    tools = make(tmp_path)
    _setup(tools, ADVICE)
    before = _snapshot(tools.path)
    got = call(tools, "memory_stats", {"view": "duplicates"})
    first = got["groups"][0]
    assert first["advised"] is True                                 # 分数更低也排第一
    assert [m["id"] for m in first["memories"]] == ["scene:scene_a", "scene:scene_new"]
    assert [m["side"] for m in first["memories"]] == ["A", "B"]
    assert all(m["body"] for m in first["memories"])
    assert first["reason"] == "同一天同一件事，A 更全"
    assert "留 scene:scene_a" in first["suggestion"] and "replaced_by=scene:scene_a" in first["suggestion"]
    assert first["conflicts"] == ["可能冲突：年龄：5岁 和 7岁"]
    assert "advised_note" in got
    rest = got["groups"][1:]
    assert rest and not any(g.get("advised") for g in rest)
    assert all({m["id"] for m in g["memories"]} != {"scene:scene_a", "scene:scene_new"} for g in rest)
    assert _snapshot(tools.path) == before                         # 只读：记忆和重复对都没动


def test_advised_pair_disappears_after_ayu_handles_it(tmp_path):
    tools = make(tmp_path)
    _setup(tools, ADVICE)
    call(tools, "edit_memory", {"id": "scene:scene_new", "status": "outdated", "replaced_by": "scene:scene_a",
                                "reason": "和 scene_a 是同一件事"})
    got = call(tools, "memory_stats", {"view": "duplicates"})
    assert not any(g.get("advised") for g in got["groups"]) and "advised_note" not in got


def test_limit_counts_advised_first(tmp_path):
    tools = make(tmp_path)
    _setup(tools, ADVICE)
    groups = call(tools, "memory_stats", {"view": "duplicates", "limit": 1})["groups"]
    assert len(groups) == 1 and groups[0]["advised"]


def test_no_or_bad_advice_file_keeps_old_order(tmp_path):
    tools = make(tmp_path)
    _setup(tools, None)
    plain = call(tools, "memory_stats", {"view": "duplicates"})
    assert not any(g.get("advised") for g in plain["groups"]) and "advised_note" not in plain
    (tools.path.parent / "dup-advice.json").write_text("{坏的", encoding="utf-8")
    assert call(tools, "memory_stats", {"view": "duplicates"}) == plain


def test_suggestion_wording():
    assert "related_ids" in suggestion({"a": "x", "b": "y", "verdict": "keep_both", "relation": "related"})
    assert "说法相反但都对" in suggestion({"a": "x", "b": "y", "verdict": "keep_both", "relation": "contrasts_with"})
    s = suggestion({"a": "x", "b": "y", "verdict": "supersede", "keep": "B"})
    assert "取代" in s and "留 scene:y" in s and "scene:x 用 edit_memory" in s
