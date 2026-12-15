import asyncio
import hashlib
import json
import sqlite3
from array import array

import pytest

from weimian_memory import importer, store, vectors
from tests.fake_legacy import build


@pytest.fixture
def imported(tmp_path):
    db, idx = build(tmp_path)
    cache = tmp_path / "cache.sqlite3"
    c = sqlite3.connect(cache)
    c.execute("CREATE TABLE vec (k TEXT PRIMARY KEY, v BLOB)")
    key = hashlib.sha256("Qwen/Qwen3-Embedding-8B\0躲雨".encode()).hexdigest()
    c.execute("INSERT INTO vec VALUES (?, ?)", (key, array("f", [0.6, 0.8, 0, 0]).tobytes()))
    c.commit()
    c.close()
    out = tmp_path / "out" / "memory.sqlite3"
    counts = importer.run(db, idx, out, cue_cache=cache)
    conn = sqlite3.connect(out)
    conn.row_factory = sqlite3.Row
    yield conn, counts, (db, idx, out)
    conn.close()


def test_memories_status_and_fields(imported):
    conn, counts, _ = imported
    rows = {r["id"]: r for r in conn.execute("SELECT * FROM memories")}
    assert set(rows) == {"scene_a", "scene_b", "scene_self", "scene_new", "event_old", "event_new"}
    a = rows["scene_a"]
    assert (a["status"], a["title"], a["date"], a["revision"]) == ("active", "下雨那天", "2026-09-01", 2)
    assert json.loads(a["cues"]) == ["躲雨", "打雷"]
    assert a["importance"] == 7 and a["origin"] == "legacy-import"
    extra = json.loads(a["extra"])
    assert extra["canonical_domain"] == "life" and "tagged_entities" not in extra and "scene_cues" not in extra
    assert rows["scene_b"]["status"] == "archived" and rows["scene_b"]["date"] == ""
    assert json.loads(rows["scene_b"]["cues"]) == ["单个cue"]
    assert rows["scene_self"]["pinned"] == 1 and rows["scene_a"]["pinned"] == 0
    assert rows["event_old"]["status"] == "superseded" and rows["event_old"]["replaced_by"] == "event_new"
    assert rows["scene_new"]["source_event_id"] == "event_old" and rows["scene_a"]["source_event_id"] is None
    assert rows["event_new"]["replaced_by"] is None and rows["event_new"]["date"] == "2026-10-30"
    assert "body" not in json.loads(rows["event_new"]["extra"])
    assert counts["scene_active"] == 3 and counts["event_superseded"] == 1


def test_narrative_goes_to_archive_and_secrets_do_not(imported):
    conn, _, _ = imported
    sources = {r[0] for r in conn.execute("SELECT source FROM archive")}
    assert "legacy_narrative" in sources
    assert not sources & {"historical_works", "persona_events", "persona_session_state", "persona_global_state"}   # 旧梦、旧心绪不再存档
    dump = "\n".join(r[0] for r in conn.execute("SELECT payload FROM archive"))
    assert "sk-secret" not in dump
    assert not conn.execute("SELECT 1 FROM memories WHERE id='narr_1'").fetchone()


def test_revisions_aliases_relations_mailbox_evidence(imported):
    conn, _, _ = imported
    revs = conn.execute("SELECT number, title, fields FROM revisions WHERE memory_id='scene_a' ORDER BY number").fetchall()
    assert [r["title"] for r in revs] == ["旧标题", "下雨那天"]
    assert json.loads(revs[0]["fields"])["cues"] == ["打雷"]
    assert not conn.execute("SELECT 1 FROM revisions WHERE memory_id='narr_1'").fetchone()
    assert conn.execute("SELECT memory_id FROM aliases WHERE alias='072a3acc0706'").fetchone()[0] == "scene_a"
    # 双向的 echoes 只存一条；不活跃的不导
    assert [tuple(r) for r in conn.execute("SELECT a, b, type, note FROM relations")] == [("scene_a", "scene_self", "echoes", "都下雨")]
    assert [tuple(r) for r in conn.execute("SELECT event_id, status, revision FROM mailbox")] == [("event_new", "approved", 2)]
    ev = conn.execute("SELECT memory_id, role, text, raw_id, session FROM evidence ORDER BY id").fetchall()
    assert [tuple(e) for e in ev] == [("event_new", "user", "下雨了", 7, "main"),
                                      ("event_new", "user", "原话库里没有这句", None, "main")]
    raw = conn.execute("SELECT id, session, role, text, message_id, ts FROM raw_messages WHERE id<=8 ORDER BY id").fetchall()
    assert [tuple(r)[:5] for r in raw] == [(7, "main", "user", "下雨了", "m7"), (8, "main", "assistant", "我在", "m8")]
    assert raw[1]["ts"] - raw[0]["ts"] == 5          # +08:00 和 +00:00 换算到同一条时间线
    assert json.loads(conn.execute("SELECT extra FROM raw_messages WHERE id=8").fetchone()[0])["original_session"] \
        == "main-reroll-0123456789abcdef"
    assert conn.execute("SELECT ts FROM evidence").fetchone()[0] == raw[0]["ts"]


def test_vectors_reused_and_queue(imported):
    conn, counts, _ = imported
    parts = {(r[0], r[1]) for r in conn.execute("SELECT memory_id, part FROM vectors")}
    assert ("scene_a", 0) in parts and ("event_new", 0) in parts
    assert ("scene_new", 0) not in parts            # 旧系统还没更新完，不拿旧向量
    assert ("scene_self", 1) in parts and ("scene_self", 2) not in parts   # 没向量的分段不导
    assert ("scene_a", -1) in parts and ("scene_a", -2) not in parts       # 只有"躲雨"在缓存里
    v = vectors.from_blob(conn.execute("SELECT vector FROM vectors WHERE memory_id='event_new'").fetchone()[0])
    assert list(v) == pytest.approx([0, 1, 0, 0])   # 重新归一化
    pending = {r[0] for r in conn.execute("SELECT memory_id FROM vector_pending")}
    assert pending == {"scene_new", "scene_a", "scene_b", "event_old"}
    assert counts["vectors_queued_behind"] == 1 and counts["vectors_queued_cue"] == 1


def test_hits_and_fts(imported):
    conn, _, _ = imported
    assert [tuple(r) for r in conn.execute("SELECT memory_id, kind, session FROM hits")] == [("scene_a", "recall", "main")]
    found = conn.execute("SELECT memory_id FROM memory_terms WHERE memory_terms MATCH '\"躲雨\"'").fetchall()
    assert [r[0] for r in found] == ["scene_a"]


def test_refuses_to_overwrite_and_replace_works(imported):
    _, _, (db, idx, out) = imported
    with pytest.raises(SystemExit):
        importer.run(db, idx, out)
    importer.run(db, idx, out, replace=True)
    assert not (out.parent / (out.name + ".importing")).exists()


def test_failed_check_leaves_no_file(tmp_path, monkeypatch):
    db, idx = build(tmp_path)
    out = tmp_path / "x.sqlite3"
    monkeypatch.setattr(importer, "import_rest", lambda src, dst, counts: None)   # 原话一条没导 → 核对失败
    with pytest.raises(RuntimeError, match="原话"):
        importer.run(db, idx, out)
    assert not out.exists() and not list(tmp_path.glob("x.sqlite3.importing*"))


class FakeEmbedder:
    model = "fake"

    def __init__(self):
        self.calls = []

    async def embed(self, texts, *, query):
        self.calls.append(list(texts))
        return [vectors.normalize([1, len(t), 0, 0]) for t in texts]


def test_fill_pending_only_missing_cue_then_full_after_edit(imported):
    conn, _, (_, _, out) = imported
    conn.close()
    fake = FakeEmbedder()
    with store.transaction(out) as c:
        c.execute("DELETE FROM vector_pending WHERE memory_id != 'scene_a'")
    result = asyncio.run(vectors.fill_pending(out, fake))
    assert fake.calls == [["打雷"]] and result["remaining"] == 0     # 只补缺的 cue，分段和整篇不重算
    with store.reading(out) as c:
        assert {r[0] for r in c.execute("SELECT part FROM vectors WHERE memory_id='scene_a'")} == {0, -1, -2}
    # 改了正文：整篇和 cue 全部重算
    with store.transaction(out) as c:
        c.execute("UPDATE memories SET body='全新的正文' WHERE id='scene_a'")
        vectors.queue(c, "scene_a")
    fake.calls.clear()
    asyncio.run(vectors.fill_pending(out, fake))
    assert fake.calls == [["全新的正文", "躲雨", "打雷"]]


def test_fill_pending_failure_stays_queued(imported):
    conn, _, (_, _, out) = imported
    conn.close()

    class Broken:
        model = "x"

        async def embed(self, texts, *, query):
            raise vectors.EmbeddingError("向量模型返回 HTTP 503")

    result = asyncio.run(vectors.fill_pending(out, Broken()))
    assert result["status"] == "pending" and result["done"] == 0
    with store.reading(out) as c:
        errors = [r[0] for r in c.execute("SELECT last_error FROM vector_pending WHERE attempts>0")]
    assert errors == ["向量模型返回 HTTP 503"]   # 第一条失败就停，不把整条队列都试一遍


def test_copy_live_makes_same_database(tmp_path):
    import sqlite3
    from weimian_memory.importer import copy_live
    src = tmp_path / "live.sqlite"
    with sqlite3.connect(src) as conn:
        conn.execute("CREATE TABLE t (x)")
        conn.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(5000)])
    copy_live(src, tmp_path / "copy.sqlite", pages=2)
    with sqlite3.connect(tmp_path / "copy.sqlite") as conn:
        assert conn.execute("SELECT count(*), sum(x) FROM t").fetchone() == (5000, sum(range(5000)))



def test_reroll_replaced_replies_marked_superseded(tmp_path):
    import sqlite3
    db, idx = build(tmp_path)
    out = tmp_path / "m.sqlite3"
    counts = importer.run(db, idx, out)
    conn = sqlite3.connect(out)
    marked = {r[0] for r in conn.execute("SELECT id FROM raw_messages WHERE json_extract(extra,'$.superseded')=1")}
    assert marked == {8} and counts["raw_superseded"] == 1
