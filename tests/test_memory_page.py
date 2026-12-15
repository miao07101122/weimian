"""记忆页：认证、每页能打开、名字不写死、转义、看页面不算"被想起"、列表/搜索/日期线/里程碑等读出来的内容。"""
import pytest

from weimian_memory import store
from weimian_memory.web import pages
from weimian_memory.web.render import Names
from tests.memory_page_demo import AI, PAGES, TOKEN, USER, client

AUTH = {"Authorization": f"Bearer {TOKEN}"}
HTML_PAGES = [p for p in PAGES if "/api/" not in p and p != "/memory/m/nope"] + [
    "/memory/m/scene:s_rain", "/memory/m/e_old", "/memory/m/s_archived", "/memory/timeline?kind=event",
    "/memory/drafts?tab=rejected", "/memory/m/s_noodle/history"]
API = ["/memory/api/overview", "/memory/api/memories", "/memory/api/memories/s_rain", "/memory/api/memories/s_trip/history",
       "/memory/api/timeline", "/memory/api/drafts",
       "/memory/api/organize", "/memory/api/duplicates", "/memory/api/unused"]


TOTAL = 20                     # 演示库有效的 Scene 条数（11-22 起只列 Scene）


@pytest.fixture
def demo(tmp_path):
    c, db = client(tmp_path)
    with c:
        yield c, db


def hits(db):
    with store.reading(db) as conn:
        return conn.execute("SELECT count(*) FROM hits").fetchone()[0]


def test_everything_needs_the_bearer(demo):
    c, _ = demo
    for url in HTML_PAGES[:6] + API[:4] + ["/memory/assets/page.css"]:
        assert c.get(url).status_code == 401, url
        assert c.get(url, headers={"Authorization": "Bearer " + "x" * 32}).status_code == 401, url
        assert c.get(url, headers={"Cookie": "ayu_home_session=abc"}).status_code == 401, url
    for url in ["/memory/api/memories/s_rain/edit", "/memory/api/memories/s_rain/status", "/memory/api/drafts/x",
                "/memory/api/organize/retry", "/memory/api/duplicates/keep", "/memory/api/duplicates/separate"]:
        assert c.post(url, json={}).status_code == 401, url


def test_old_dashboard_address_redirects(demo):
    c, _ = demo
    for url in ("/memory/dashboard", "/memory/dashboard/", "/memory"):
        r = c.get(url, follow_redirects=False)
        assert r.status_code == 307 and r.headers["location"] == "/memory/", url


def test_every_page_opens_with_names_from_settings(demo):
    c, db = demo
    before = hits(db)
    for url in HTML_PAGES:
        r = c.get(url, headers=AUTH)
        assert r.status_code == 200, url
        assert r.headers["content-type"].startswith("text/html") and r.headers["cache-control"] == "no-store"
        text = r.text
        assert "阿沧" not in text and "小舟" not in text, url          # 名字只从设置来
        assert '<nav class="tabs"' in text and "/memory/assets/page.css?v=" in text, url
    assert AI in c.get("/memory/", headers=AUTH).text                    # "3 份记忆稿等阿澈检查"
    detail = c.get("/memory/m/s_birthday", headers=AUTH).text
    assert f"<b>{USER}</b>" in detail and f"<b>{AI}</b>" in detail
    for url in API:
        assert c.get(url, headers=AUTH).status_code == 200, url
    assert hits(db) == before                                           # 记忆页里看、搜都不算"被想起"


def test_names_fall_back_to_env(tmp_path, monkeypatch):
    monkeypatch.setenv("WEIMIAN_AI_NAME", "小白")
    monkeypatch.setenv("WEIMIAN_USER_NAME", "阿青")
    c, _ = client(tmp_path, names=None)
    with c:
        text = c.get("/memory/m/s_birthday", headers=AUTH).text
    assert "<b>阿青</b>" in text and "<b>小白</b>" in text and "小满" not in text


def test_missing_memory_and_bad_params(demo):
    c, _ = demo
    r = c.get("/memory/m/nope", headers=AUTH)
    assert r.status_code == 404 and "没有这条记忆" in r.text and '<nav class="tabs"' in r.text
    assert c.get("/memory/api/memories/nope", headers=AUTH).status_code == 404
    assert c.get("/memory/timeline?month=2026-1", headers=AUTH).status_code == 400
    assert c.get("/memory/api/memories?status=deleted", headers=AUTH).status_code == 400
    assert c.get("/memory/api/memories?cursor=xyz", headers=AUTH).status_code == 400
    assert c.get("/memory/api/drafts?tab=everything", headers=AUTH).status_code == 400
    assert c.get("/memory/assets/../app.py", headers=AUTH).status_code == 404


def test_text_from_the_database_is_escaped(demo):
    c, db = demo
    evil = '<script>alert(1)</script>"><img src=x onerror=alert(2)>'
    with store.transaction(db) as conn:
        conn.execute("UPDATE memories SET title=?, body=?, moods=? WHERE id='s_rain'", (evil, evil + "\n## " + evil,
                                                                                    store.dumps([evil])))
        conn.execute("UPDATE quotes SET text=? WHERE memory_id='s_noodle'", (evil,))
        conn.execute("UPDATE evidence SET text=? WHERE memory_id='s_birthday'", (evil,))
    month = c.get("/memory/api/memories/s_rain", headers=AUTH).json()["shown_date"][:7]
    for url in ["/memory/", "/memory/m/s_rain", "/memory/m/s_rain/edit", "/memory/m/s_rain/history",
                f"/memory/timeline?month={month}",
                "/memory/m/s_birthday", "/memory/duplicates", "/memory/?q=%3Cscript%3E"]:
        text = c.get(url, headers=AUTH).text
        assert "<script>alert" not in text and "<img src=x" not in text, url
        assert "&lt;script&gt;" in text, url


def test_list_search_and_filters(demo):
    c, _ = demo
    get = lambda **p: c.get("/memory/api/memories", params=p, headers=AUTH).json()  # noqa: E731
    first = get()
    ids = [i["id"] for i in first["items"]]
    assert first["total"] == TOTAL and "s_archived" not in ids and "s_old_plan" not in ids
    assert not any(i.startswith("e_") for i in ids)               # 11-22 起旧 Event 留档不列
    dates = [i["date"] for i in first["items"]]
    assert dates == sorted(dates, reverse=True)
    if first["next_cursor"]:
        second = get(cursor=first["next_cursor"])
        assert not set(ids) & {i["id"] for i in second["items"]} and len(ids) + len(second["items"]) == TOTAL
    assert {i["id"] for i in get(q="雨")["items"]} == {"s_rain", "s_rain2", "s_new_plan"}
    assert [i["id"] for i in get(q="我们试试吧")["items"]] == ["s_together"]    # 原话也能搜
    assert [i["id"] for i in get(q="透明伞 门后")["items"]] == ["s_rain2"]        # 几个词都要有
    assert {i["id"] for i in get(mood="心动")["items"]} == {"s_meet", "s_together"}
    assert [i["id"] for i in get(status="outdated")["items"]] == ["s_old_plan"]
    assert {"s_archived", "s_old_plan"} <= {i["id"] for i in get(status="all", cursor="")["items"]} | \
        {i["id"] for i in get(status="all", cursor=get(status="all")["next_cursor"])["items"]}
    assert all(i["kind"] == "scene" for i in get(kind="event")["items"])     # 旧参数照收，只给 Scene
    rain = next(i for i in get(q="躲雨")["items"] if i["id"] == "s_rain")
    assert rain["recalled"]["count"] == 5 and rain["moods"] == ["安心", "温暖"]


def test_detail_shows_everything_about_a_memory(demo):
    c, _ = demo
    d = c.get("/memory/api/memories/scene:s_rain", headers=AUTH).json()
    assert d["id"] == "s_rain" and d["status"] == "active" and d["hits"] == {"recall": 5}
    assert [r["bare"] for r in d["related"]] == ["s_rain2"] and d["related"][0]["label"] == "彼此回响"
    birthday = c.get("/memory/api/memories/s_birthday", headers=AUTH).json()
    # 11-22：写成它的 Event 的原话复制到了 Scene 上；里程碑并进了想起它的说法
    assert len(birthday["evidence"]) >= 2 and "第一个生日" in birthday["cues"] and not birthday["milestone"]
    old = c.get("/memory/api/memories/s_old_plan", headers=AUTH).json()
    assert old["status"] == "outdated" and old["replaced_by"] == {"id": "s_new_plan", "title": "爬山改成去看展"}
    html = c.get("/memory/m/s_old_plan", headers=AUTH).text
    assert "已过时：自动召回不再带它" in html and "/memory/m/s_new_plan" in html and "恢复" in html
    pinned = c.get("/memory/m/s_self", headers=AUTH).text
    assert "自我身份入口" in pinned and f"{AI}自己的工具改不了它" in pinned
    superseded = c.get("/memory/m/e_old", headers=AUTH).text
    assert "已经被整理出的新版替代" in superseded and 'data-open="outdate"' not in superseded


def test_image_memories_show_when_the_images_branch_adds_them():
    d = {"id": "s_x", "images": [{"n": 1, "description": "合照<b>", "note": "第一张合照"}]}
    html = pages.images_html(d)
    assert 'src="/memory/api/images/s_x/1"' in html and "第一张合照" in html and "合照&lt;b&gt;" in html
    assert pages.images_html({"id": "s_x"}) == ""
    assert Names("A", "B").actor("page") == "B（记忆页）"
