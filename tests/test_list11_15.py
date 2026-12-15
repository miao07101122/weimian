"""11-13 清单 11~15：回头想一遍、追问翻原话、成长轨迹、系统提议关联、导出导入。全部不联网、不调真模型。"""
import asyncio
import json

import pytest

from weimian_memory import recall as rc, store
from weimian_memory.fields import BadRequest
from weimian_memory.llm import FakeLLM
from tests.tool_helpers import call, make


def _scene_with_chat(path, n=20):
    with store.transaction(path) as conn:
        conn.execute("INSERT INTO memories (id, kind, status, title, body, date, revision, origin, extra, created_at, updated_at) "
                     "VALUES ('s1','scene','active','饺子','吃了饺子','2026-11-06',1,'write','{}','x','x')")
        for i in range(1, n + 1):
            role = "user" if i % 2 else "assistant"
            conn.execute("INSERT INTO raw_messages (id, session, role, text, at, ts, source, message_id, extra) "
                         "VALUES (?,?,?,?,?,?,?,?,'{}')", (9000 + i, "main", role, f"第{i}句饺子话，价格{i}块", "x", 1000 + i, "t", f"k{i}"))
        for i in (1, n):
            conn.execute("INSERT INTO evidence (id, memory_id, role, text, at, ts, session, message_id, raw_id, active) "
                         "VALUES (?,?,?,?,?,?,?,?,?,1)", (f"v{i}", "s1", "user", "x", "x", 1000 + i, "main", f"k{i}", 9000 + i))


# ---------- 12 追问翻原话 ----------

def test_deep_said_lines_and_read_focus(tmp_path):
    tools = make(tmp_path)
    _scene_with_chat(tools.path)
    with store.reading(tools.path) as conn:
        row = conn.execute("SELECT * FROM memories WHERE id='s1'").fetchone()
        normal = rc.said_lines(conn, row, "饺子多少钱")
        deep = rc.said_lines(conn, row, "饺子多少钱", lines=rc.DEEP_LINES, chars=rc.DEEP_CHARS)
    assert len(normal) == rc.SAID_LINES and len(deep) > len(normal)
    out = call(tools, "read", {"bucket_id": "scene:s1", "focus": "饺子多少钱"})
    assert len(out["original_words"]) == len(deep) and "原话" in out["original_words_note"]
    assert "original_words" not in call(tools, "read", {"bucket_id": "scene:s1"})


# ---------- 11 回头想一遍 ----------

def _old_scenes(path):
    with store.transaction(path) as conn:
        for mid, day in (("old1", "2025-01-01"), ("old2", "2025-01-02"), ("new1", "2025-06-01")):
            conn.execute("INSERT INTO memories (id, kind, status, title, body, date, revision, origin, extra, created_at, updated_at) "
                         "VALUES (?,'scene','active',?,?,?,1,'write','{}','x','x')", (mid, mid, "她在读大" + mid, day))


def test_reflect_off_by_default_and_changes_status_only(tmp_path, monkeypatch):
    from weimian_memory import reflect, task_models
    from weimian_memory.models import Model
    tools = make(tmp_path)
    _old_scenes(tools.path)
    f = tmp_path / "task-models.json"
    a = Model("a", "anthropic", "https://x.example/v1", "a", "k")
    t = task_models.TaskLLM("reflect", tools.path, {"a": a}, f, {"WEIMIAN_MODEL_BACKGROUND": "a"})
    assert not t                                               # 后台有默认模型也不跑
    assert asyncio.run(reflect.run(tools.path, t, None))["status"] == "off"
    monkeypatch.setattr(reflect, "later_ones", lambda conn, index, row: [conn.execute(
        "SELECT * FROM memories WHERE id='new1'").fetchone()] if row["id"] == "old1" else [])
    monkeypatch.setattr(reflect, "pick", lambda conn, k=6: conn.execute(
        "SELECT * FROM memories WHERE id IN ('old1','old2') ORDER BY id").fetchall())
    reply = json.dumps({"items": [{"id": "old1", "verdict": "outdated", "replaced_by": "new1", "reason": "升年级了"},
                                  {"id": "old2", "verdict": "outdated", "replaced_by": "scene_a", "reason": "乱指"}]})
    llm = FakeLLM(reply)
    got = asyncio.run(reflect.run(tools.path, llm, None))
    assert got["outdated"] == 1 and got["keep"] == 1           # 没指对后来那条的不算过时
    with store.reading(tools.path) as conn:
        old1 = conn.execute("SELECT * FROM memories WHERE id='old1'").fetchone()
        assert old1["status"] == "outdated" and old1["replaced_by"] == "new1" and old1["body"] == "她在读大old1"
    log = reflect.listing(tools.path)
    assert len(log["items"]) == 1 and log["kept"] == 1
    assert reflect.undo(tools.path, log["items"][0]["id"])["status"] == "active"
    with pytest.raises(Exception):
        reflect.undo(tools.path, log["items"][0]["id"])


def test_reflect_page(tmp_path):
    from tests.memory_page_demo import TOKEN, client
    c, _ = client(tmp_path)
    with c:
        r = c.get("/memory/reflect", headers={"Authorization": f"Bearer {TOKEN}"})
        assert r.status_code == 200 and "回头想一遍" in r.text
        assert "默认停用" in r.text


# ---------- 13 成长轨迹 ----------

def test_growth_view_and_page(tmp_path):
    tools = make(tmp_path)
    _old_scenes(tools.path)
    with store.transaction(tools.path) as conn:
        conn.execute("UPDATE memories SET moods='[\"开心\"]', favorite=1 WHERE id='old1'")
    got = call(tools, "memory_stats", {"view": "growth"})
    jan = [m for m in got["items"] if m["month"] == "2025-01"][0]
    assert jan["memories"] == 2 and jan["moods"] == ["开心"] and jan["favorites"][0]["id"] == "scene:old1"
    assert [m["month"] for m in call(tools, "memory_stats", {"view": "growth", "month_to": "2025-01"})["items"]][-1] == "2025-01"
    from tests.memory_page_demo import TOKEN, client
    c, _ = client(tmp_path / "p")
    with c:
        r = c.get("/memory/growth", headers={"Authorization": f"Bearer {TOKEN}"})
        assert r.status_code == 200 and "成长" in r.text


# ---------- 14 系统提议关联 ----------

def _put_vec(conn, mid, v):
    from weimian_memory import vectors
    conn.execute("INSERT OR REPLACE INTO vectors VALUES (?,0,'','h',?)", (mid, vectors.to_blob(vectors.normalize(v))))


def test_link_suggestions_only_propose(tmp_path):
    from weimian_memory import link_suggest
    tools = make(tmp_path)
    _old_scenes(tools.path)
    with store.transaction(tools.path) as conn:
        conn.execute("DELETE FROM vectors")
        _put_vec(conn, "old1", [1, 0, 0])
        _put_vec(conn, "old2", [0.68, 0.733, 0])     # 余弦约 0.68：相近但不算重复
        _put_vec(conn, "new1", [0, 0, 1])
    assert link_suggest.scan(tools.path)["new"] == 1
    with store.reading(tools.path) as conn:
        assert conn.execute("SELECT count(*) FROM relations WHERE a IN ('old1','old2')").fetchone()[0] == 0   # 不自动连
    items = call(tools, "memory_stats", {"view": "links"})["items"]
    assert {items[0]["a"], items[0]["b"]} == {"scene:old1", "scene:old2"}
    call(tools, "edit_memory", {"id": "old1", "reason": "有关", "related_ids": ["scene:old2"]})
    assert call(tools, "memory_stats", {"view": "links"})["items"] == []
    assert link_suggest.scan(tools.path)["new"] == 0                     # 连过的不再提


def test_link_suggestion_page_dismiss(tmp_path):
    from weimian_memory import link_suggest
    from tests.memory_page_demo import TOKEN, client
    c, db = client(tmp_path)
    with store.transaction(db) as conn:
        a, b = [r[0] for r in conn.execute("SELECT id FROM memories WHERE kind='scene' AND status='active' AND pinned=0 LIMIT 2")]
        conn.execute("INSERT INTO link_suggestions (a, b, score, found_at) VALUES (?,?,0.7,'x')", tuple(sorted((a, b))))
    h = {"Authorization": f"Bearer {TOKEN}", "Origin": "https://w.example", "X-Weimian-Browser-Host": "w.example"}
    with c:
        assert "可能有关" in c.get("/memory/duplicates", headers=h).text
        assert c.post("/memory/api/links", json={"a": a, "b": b, "link": False}, headers=h).status_code == 200
        assert "可能有关" not in c.get("/memory/duplicates", headers=h).text


# ---------- 15 导出导入 ----------

def test_export_import_only_adds_missing(tmp_path):
    from weimian_memory import export
    tools = make(tmp_path)
    _old_scenes(tools.path)
    call(tools, "edit_memory", {"id": "old1", "reason": "x", "related_ids": ["scene:new1"], "favorite": True})
    data = export.dump(tools.path)
    assert data["format"] == export.FORMAT and any(m["id"] == "old1" for m in data["memories"])
    other = tmp_path / "other"
    other.mkdir()
    fresh = make(other)
    with store.transaction(fresh.path) as conn:
        conn.execute("UPDATE memories SET title='别动我' WHERE id='scene_a'")
    peek = export.load(fresh.path, data)
    assert peek["dry_run"] and peek["new"] == 3
    with store.reading(fresh.path) as conn:
        assert conn.execute("SELECT count(*) FROM memories WHERE id='old1'").fetchone()[0] == 0
    got = export.load(fresh.path, data, dry_run=False)
    assert got["imported"] == 3
    with store.reading(fresh.path) as conn:
        assert conn.execute("SELECT favorite FROM memories WHERE id='old1'").fetchone()[0] == 1
        assert conn.execute("SELECT title FROM memories WHERE id='scene_a'").fetchone()[0] == "别动我"
        assert conn.execute("SELECT count(*) FROM relations WHERE (a='old1' AND b='new1') OR (a='new1' AND b='old1')").fetchone()[0] == 1
    assert export.load(fresh.path, data, dry_run=False)["new"] == 0
    with pytest.raises(BadRequest):
        export.load(fresh.path, {"format": "x"})


def test_export_import_routes(tmp_path):
    from tests.memory_page_demo import TOKEN, client
    c, _ = client(tmp_path)
    h = {"Authorization": f"Bearer {TOKEN}", "Origin": "https://w.example", "X-Weimian-Browser-Host": "w.example"}
    with c:
        assert "导出导入" in c.get("/memory/backup", headers=h).text
        r = c.get("/memory/api/export", headers=h)
        assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
        got = c.post("/memory/api/import", json={"data": r.json()}, headers=h).json()
        assert got["dry_run"] and got["new"] == 0
