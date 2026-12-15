"""只读工具：search（搜索 / 按日期翻）、read、memory_stats、沉淀信箱的 list/read。"""
import pytest

from weimian_memory import store
from weimian_memory.fields import BadRequest, Conflict
from tests.tool_helpers import call, ids, make


def test_search_finds_by_vector_keyword_and_rerank(tmp_path):
    tools = make(tmp_path)
    result = call(tools, "search", {"query": "下雨那天我们躲雨了吗"})
    assert ids(result)[0] == "scene:scene_a"
    top = result["items"][0]
    assert set(top["matched"]) >= {"向量", "关键词"} and top["score"] >= 0.3
    assert "scene:scene_b" not in ids(result)          # 归档的默认不搜
    with store.reading(tools.path) as conn:
        assert conn.execute("SELECT count(*) FROM hits WHERE memory_id='scene_a' AND kind='search'").fetchone()[0] == 1


def test_search_status_all_and_kind_filter(tmp_path):
    tools = make(tmp_path)
    assert "scene:scene_b" in ids(call(tools, "search", {"query": "归档的事", "status": "all"}))
    assert "scene:scene_a" in ids(call(tools, "search", {"query": "躲雨", "kind": "event"}))   # 旧参数照收不报错，只有 Scene


def test_search_date_filter_is_real(tmp_path):
    tools = make(tmp_path)
    assert ids(call(tools, "search", {"query": "躲雨", "date_from": "2026-10-01"})) == []
    assert ids(call(tools, "search", {"query": "躲雨", "date": "2026-09"})) == ["scene:scene_a"]   # 旧参数 date 也能筛
    with pytest.raises(BadRequest):
        call(tools, "search", {"query": "躲雨", "date_from": "10月1日"})


def test_search_without_vectors_uses_keywords(tmp_path):
    tools = make(tmp_path, embedder=False, reranker=False)
    result = call(tools, "search", {"query": "躲雨"})
    assert ids(result) == ["scene:scene_a"] and result["items"][0]["matched"] == ["关键词"]
    assert "只按关键词" in result["notes"][0]


def test_search_broken_vectors_still_answers(tmp_path):
    tools = make(tmp_path, broken=True)
    result = call(tools, "search", {"query": "躲雨"})
    assert ids(result) == ["scene:scene_a"] and "向量暂时不可用" in result["notes"][0]


def test_browse_by_date_pages(tmp_path):
    tools = make(tmp_path)
    page = call(tools, "search", {"query": "", "max_results": 2, "date_from": "2026-01-01"})
    # 11-22 起只翻 Scene：旧 Event 迁成了待处理的稿
    assert ids(page) == ["scene:scene_self", "scene:scene_a"] and page["has_more"]
    rest = call(tools, "search", {"query": "", "max_results": 2, "date_from": "2026-01-01", "cursor": page["next_cursor"]})
    assert ids(rest) == ["scene:scene_new"]
    newest = call(tools, "search", {"query": "", "max_results": 1, "date_from": "2026-01-01", "order": "newest"})
    assert ids(newest) == ["scene:scene_new"]


def test_read_full_by_any_id(tmp_path):
    tools = make(tmp_path)
    for key in ("scene:scene_a", "scene_a", "072a3acc0706"):
        assert call(tools, "read", {"bucket_id": key})["id"] == "scene:scene_a"
    full = call(tools, "read", {"bucket_id": "scene_a"})
    assert full["cues"] == ["躲雨", "打雷"] and "## 后续" in full["body"]
    assert full["related"][0]["id"] == "scene:scene_self" and full["recalled"]["count"] >= 1
    event = call(tools, "read", {"bucket_id": "event:event_new"})
    assert event["evidence"][0]["text"] == "下雨了"
    old = call(tools, "read", {"id": "event_old"})
    assert old["status"] == "已被新版替代" and old["replaced_by"] == "event_new"
    with pytest.raises(BadRequest, match="没有这条记忆"):
        call(tools, "read", {"bucket_id": "scene:nope"})


def test_stats_views(tmp_path):
    tools = make(tmp_path)
    overview = call(tools, "memory_stats")
    assert overview["counts"]["scene_active"] == 3 and overview["drafts_pending"] == 1
    never = call(tools, "memory_stats", {"view": "never_used"})
    assert "scene:scene_a" not in ids(never) and "scene:scene_self" in ids(never)   # scene_a 被召回过
    assert call(tools, "memory_stats", {"view": "duplicates"})["note"] == "还没扫过现有重复"
    with pytest.raises(BadRequest):
        call(tools, "memory_stats", {"view": "everything"})


def test_browse_allows_bigger_pages(tmp_path):
    tools = make(tmp_path)
    assert len(ids(call(tools, "search", {"max_results": 50, "date_from": "2026-01-01"}))) == 3
    with pytest.raises(BadRequest):
        call(tools, "search", {"query": "躲雨", "max_results": 50})
