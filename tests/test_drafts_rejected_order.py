"""阿澈取拒稿（12-02 t5k）：按拒绝时间倒序、按北京日期取、翻页不乱。"""
import pytest

from weimian_memory import drafts, store
from weimian_memory.fields import BadRequest
from tests.tool_helpers import call, make

# (标题, 拒绝时间 UTC)；北京时间 = UTC+8
REJECTS = [
    ("十一月底拒的", "2026-11-30T03:00:00+00:00"),   # 北京 11-30 11:00
    ("昨天北京深夜", "2026-12-01T15:30:00+00:00"),   # 北京 12-01 23:30
    ("今天北京凌晨", "2026-12-01T16:10:00+00:00"),   # 北京 12-02 00:10
    ("今天下午", "2026-12-02T07:00:00+00:00"),       # 北京 12-02 15:00
    ("今天晚上", "2026-12-02T12:00:00+00:00"),       # 北京 12-02 20:00
]


def _setup(tmp_path):
    tools = make(tmp_path)
    with store.transaction(tools.path) as conn:
        conn.execute("DELETE FROM drafts")
        # 故意乱序写入、created_at 和拒绝顺序相反：排序只能看拒绝时间
        for i, (title, at) in enumerate(reversed(REJECTS)):
            did = drafts.insert(conn, title=title, body="b", date="2026-11-20", raw_ids=[])
            conn.execute("UPDATE drafts SET status='rejected', reason='r', created_at=?, updated_at=? WHERE id=?",
                         (f"2026-11-2{i}T00:00:00+00:00", at, did))
        drafts.insert(conn, title="待处理的", body="b", date="2026-12-02", raw_ids=[])
    return tools


def _list(tools, **args):
    return call(tools, "review_memory_drafts", {"action": "list", "status": "rejected", **args})


def test_rejected_newest_first_with_rejected_at(tmp_path):
    out = _list(_setup(tmp_path))
    assert [x["title"] for x in out["items"]] == [t for t, _ in reversed(REJECTS)]
    assert out["items"][0]["rejected_at"] == "2026-12-02 20:00"
    assert out["items"][2]["rejected_at"] == "2026-12-02 00:10"
    assert "倒序" in out["note"]


def test_rejected_by_beijing_day(tmp_path):
    tools = _setup(tmp_path)
    today = _list(tools, rejected_from="2026-12-02", rejected_to="2026-12-02")
    assert [x["title"] for x in today["items"]] == ["今天晚上", "今天下午", "今天北京凌晨"]
    assert today["matched"] == 3 and today["rejected_range"] == ["2026-12-02", "2026-12-02"]
    assert [x["title"] for x in _list(tools, rejected_to="2026-12-01")["items"]] == ["昨天北京深夜", "十一月底拒的"]
    assert [x["title"] for x in _list(tools, rejected_from="2026-12-01")["items"]][-1] == "昨天北京深夜"


def test_rejected_paging_keeps_order(tmp_path):
    tools = _setup(tmp_path)
    first = _list(tools, limit=2)
    second = _list(tools, limit=2, cursor=first["next_cursor"])
    third = _list(tools, limit=2, cursor=second["next_cursor"])
    got = [x["title"] for page in (first, second, third) for x in page["items"]]
    assert got == [t for t, _ in reversed(REJECTS)] and third["has_more"] is False
    # 带日期范围翻页
    a = _list(tools, limit=2, rejected_from="2026-12-02", rejected_to="2026-12-02")
    b = _list(tools, limit=2, rejected_from="2026-12-02", rejected_to="2026-12-02", cursor=a["next_cursor"])
    assert [x["title"] for x in a["items"] + b["items"]] == ["今天晚上", "今天下午", "今天北京凌晨"]
    assert b["matched"] == 3 and b["has_more"] is False


def test_bad_range_and_other_status(tmp_path):
    tools = _setup(tmp_path)
    with pytest.raises(BadRequest, match="YYYY-MM-DD"):
        _list(tools, rejected_from="今天")
    with pytest.raises(BadRequest, match="不能晚于"):
        _list(tools, rejected_from="2026-12-03", rejected_to="2026-12-01")
    with pytest.raises(BadRequest, match="status=rejected"):
        call(tools, "review_memory_drafts", {"action": "list", "rejected_from": "2026-12-02"})
    pending = call(tools, "review_memory_drafts", {"action": "list"})
    assert [x["title"] for x in pending["items"]] == ["待处理的"] and "rejected_at" not in pending["items"][0]


def test_web_rejected_tab_same_order(tmp_path):
    from weimian_memory.web.views import drafts_view
    tools = _setup(tmp_path)
    assert [x["title"] for x in drafts_view(tools.path, "rejected")["items"]] == [t for t, _ in reversed(REJECTS)]
