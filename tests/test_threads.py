"""线索（threads.py）：整理时挂上、按日期串、召回卡片带最近几步、工具、改名合并、旧记忆补归线。不联网、不花钱。"""
import json

import pytest

from weimian_memory import organize as org, store, threads
from weimian_memory.fields import BadRequest
from weimian_memory.llm import FakeLLM
from tests.test_organize import MAIN, NAMES, chat, go, setup, ts


def new_memory(conn, mid, day, title, kind="scene"):
    now = store.now()
    conn.execute("INSERT INTO memories (id, kind, status, title, body, date, revision, origin, created_at, updated_at) "
                 "VALUES (?,?, 'active', ?, ?, ?, 1, 'write', ?, ?)", (mid, kind, title, title + "的经过", day, now, now))


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "m.sqlite3"
    store.init(p)
    with store.transaction(p) as conn:
        new_memory(conn, "e1", "2026-10-03", "树洞号第一篇")
        new_memory(conn, "e2", "2026-10-20", "树洞号第五篇")
        new_memory(conn, "e3", "2026-11-09", "树洞号第九篇", kind="scene")
        threads.attach(conn, "e2", [{"name": "树洞号小红书", "note": "发到第5篇，最高20赞"}], origin="organize")
        threads.attach(conn, "e1", [{"name": "树洞号小红书", "note": "开号，第1篇"}], origin="organize")
        threads.attach(conn, "e3", [{"name": "树洞号小红书", "note": "第9篇，400赞上热门"}], origin="assistant")
    return p


def test_entries_are_in_date_order_and_trail_shows_where_this_one_is(path):
    with store.reading(path) as conn:
        steps = threads.entries(conn, "树洞号小红书")
        assert [s["note"] for s in steps] == ["开号，第1篇", "发到第5篇，最高20赞", "第9篇，400赞上热门"]
        trail = threads.trail(conn, "e2")
    assert trail[0]["count"] == 3 and trail[0]["position"] == 2
    line = threads.trail_lines(trail)[0]
    assert "这条是第 2 步" in line and "10-03 开号，第1篇" in line and "11-09 第9篇，400赞上热门" in line


def test_tool_list_read_attach_rename_merge(path):
    listed = threads.tool(path, {"action": "list"})["threads"]
    assert listed == [{"name": "树洞号小红书", "count": 3, "first": "2026-10-03", "last": "2026-11-09"}]
    read = threads.tool(path, {"action": "read", "name": "树洞号小红书", "newest": True, "limit": 2})
    assert read["span"] == "2026-10-03 到 2026-11-09" and [s["id"] for s in read["steps"]] == ["scene:e3", "scene:e2"]
    assert "还有 1 步" in read["more"]
    with pytest.raises(BadRequest, match="像的有：树洞号小红书"):
        threads.tool(path, {"action": "read", "name": "树洞号"})
    threads.tool(path, {"action": "attach", "id": "event:e1", "name": "小金库", "note": "收藏是她自己点的"})
    assert threads.tool(path, {"action": "rename", "name": "小金库", "to": "树洞号小红书"}) == {"merged": "小金库", "into": "树洞号小红书"}
    with store.reading(path) as conn:
        assert [s["note"] for s in threads.entries(conn, "树洞号小红书")][0] == "开号，第1篇"   # 两边都有时留原来的
        assert threads.listing(conn)[0]["count"] == 3
    threads.tool(path, {"action": "detach", "id": "e3", "name": "树洞号小红书"})
    with store.reading(path) as conn:
        assert len(threads.entries(conn, "树洞号小红书")) == 2


def test_parse_items_limits():
    assert threads.parse_items(["  树洞 号 ", {"name": "「小金库」", "note": "x" * 100}]) == [
        {"name": "树洞号", "note": ""}, {"name": "小金库", "note": "x" * 80}]
    with pytest.raises(BadRequest):
        threads.parse_items([{"name": "一"}])
    with pytest.raises(BadRequest, match="最多挂 3"):
        threads.parse_items(["aa", "bb", "cc", "dd"])


def test_organize_attaches_threads_and_reuses_names(tmp_path):
    path = setup(tmp_path, chat())
    with store.transaction(path) as conn:
        new_memory(conn, "old", "2026-10-20", "第五篇")
        threads.attach(conn, "old", [{"name": "树洞号小红书", "note": "第5篇"}], origin="organize")
    seen = []

    def answer(system, user):
        seen.append(user)
        return json.dumps({"events": [{"action": "new", "title": "第九篇上热门", "body": "她的树洞号第九篇有四百个赞。",
                                       "evidence": [1, 2], "importance": 5,
                                       "threads": [{"name": "树洞号小红书", "note": "第9篇，400赞"}]}]}, ensure_ascii=False)
    got = go(org.run(path, FakeLLM(answer), [MAIN], since=ts("30", "00:00"), now=ts("31", "12:00"), names=NAMES))
    assert got["done"] >= 1 and "已有线索：树洞号小红书" in seen[0]
    # 11-22 起整理写的是待处理的稿：线索先记在稿上（他存成记忆时再挂）；备注里的数字原话里没有，清空
    with store.reading(path) as conn:
        suggested = json.loads(conn.execute("SELECT threads FROM drafts").fetchone()[0])
    assert [t["name"] for t in suggested] == ["树洞号小红书"] and suggested[0]["note"] != "第9篇，400赞"


def test_backfill_marks_everything_scanned_and_stops_on_error(path):
    with store.transaction(path) as conn:
        new_memory(conn, "e4", "2026-09-01", "六级报名")
        new_memory(conn, "e5", "2026-09-02", "吃了顿火锅")
    assert threads.backfill_left(path) == 5
    reply = json.dumps({"items": [{"n": 1, "threads": [{"name": "六级备考", "note": "报了名"}]},
                                  {"n": 9, "threads": [{"name": "乱编", "note": ""}]}]}, ensure_ascii=False)
    got = go(threads.backfill(path, FakeLLM(reply), batches=1))
    assert got == {"batches": 1, "linked": 1, "left": 0}
    with store.reading(path) as conn:
        assert threads.entries(conn, "六级备考")[0]["note"] == "报了名"
        assert conn.execute("SELECT count(*) FROM threads WHERE name='乱编'").fetchone()[0] == 0
    with store.transaction(path) as conn:
        new_memory(conn, "e6", "2026-11-10", "新的")
    failed = go(threads.backfill(path, FakeLLM(), batches=3))     # 模型出错：停，下次接着
    assert failed["batches"] == 0 and failed["left"] == 1 and "error" in failed


def test_memory_page_threads(path, tmp_path):
    from weimian_memory.web import pages_more, views
    from weimian_memory.web.pages import Ctx
    from weimian_memory.web.render import Names
    ctx = Ctx(Names("阿澈", "小满"))
    listed = pages_more.threads_page(ctx, views.threads_view(path))
    assert "树洞号小红书" in listed and "3 步" in listed and "阿澈聊到其中一步" in listed
    one = pages_more.threads_page(ctx, views.threads_view(path, "树洞号小红书"))
    assert one.index("开号，第1篇") < one.index("发到第5篇") < one.index("400赞上热门") and "第 3 步" in one
    assert "<script>" not in pages_more.threads_page(ctx, views.threads_view(path, "<script>"))
