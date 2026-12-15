"""造一个最小的假旧库和向量索引，只有导入用到的表和列。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

DIM = 4


def vec(*values):
    return json.dumps(list(values))


def build(tmp: Path) -> tuple[Path, Path]:
    db, idx = tmp / "legacy.db", tmp / "index.sqlite"
    s = sqlite3.connect(db)
    s.executescript("""
    CREATE TABLE documents (id TEXT PRIMARY KEY, kind TEXT, revision INTEGER, lifecycle TEXT, manual_surface INTEGER,
                            created_at TEXT, updated_at TEXT);
    CREATE TABLE revisions (document_id TEXT, number INTEGER, title TEXT, body_md TEXT, body_sha256 TEXT,
                            metadata_json TEXT, recorded_at TEXT, PRIMARY KEY (document_id, number));
    CREATE TABLE weimian_protected_documents (id TEXT PRIMARY KEY, title TEXT, body_md TEXT);
    CREATE TABLE event_replacements (predecessor_id TEXT PRIMARY KEY, successor_id TEXT, origin TEXT, metadata_json TEXT);
    CREATE TABLE scene_relations (id TEXT PRIMARY KEY, origin TEXT, source_scene_id TEXT, target_scene_id TEXT,
                                  lifecycle TEXT, active INTEGER, metadata_json TEXT);
    CREATE TABLE personal_records (scope TEXT, key TEXT, document_id TEXT, payload_json TEXT, revision INTEGER,
                                   deleted INTEGER, created_at TEXT, updated_at TEXT, PRIMARY KEY (scope, key));
    CREATE TABLE evidence_bindings (id TEXT PRIMARY KEY, document_id TEXT, source_id TEXT, active INTEGER, metadata_json TEXT);
    CREATE TABLE raw_events (id INTEGER PRIMARY KEY, source TEXT, source_event_id TEXT, event_hash TEXT, role TEXT,
                             text TEXT, created_at TEXT, ingested_at TEXT, conversation_id TEXT, session_id TEXT,
                             client TEXT, metadata_json TEXT);
    CREATE TABLE injection_debug (id INTEGER PRIMARY KEY, session_id TEXT, round_id TEXT, created_at TEXT, payload_json TEXT);
    CREATE TABLE raw_processing (raw_id INTEGER PRIMARY KEY, operation_id TEXT, outcome TEXT);
    CREATE TABLE index_outbox (sequence INTEGER PRIMARY KEY, document_id TEXT);
    CREATE TABLE historical_works (id TEXT PRIMARY KEY, kind TEXT, title TEXT, body_md TEXT);
    CREATE TABLE historical_work_events (origin TEXT, line_number INTEGER, work_id TEXT, event TEXT);
    CREATE TABLE diary_entries (id TEXT PRIMARY KEY, title TEXT, body_md TEXT);
    CREATE TABLE diaries (id TEXT PRIMARY KEY, title TEXT, content TEXT);
    CREATE TABLE persona_events (id INTEGER PRIMARY KEY, mood_label TEXT);
    CREATE TABLE persona_session_state (profile_id TEXT, session_id TEXT, mood_label TEXT);
    CREATE TABLE persona_global_state (profile_id TEXT PRIMARY KEY, trust REAL);
    CREATE TABLE background_state (name TEXT PRIMARY KEY, value_json TEXT);
    """)

    def doc(id, kind, lifecycle, revs, created="2026-10-01T00:00:00+00:00"):
        s.execute("INSERT INTO documents VALUES (?,?,?,?,?,?,?)",
                  (id, kind, len(revs), lifecycle, 1, created, "2026-10-02T00:00:00+00:00"))
        for n, (title, body, meta) in enumerate(revs, 1):
            s.execute("INSERT INTO revisions VALUES (?,?,?,?,?,?,?)",
                      (id, n, title, body, "x", json.dumps(meta, ensure_ascii=False), f"2026-10-0{n}T00:00:00+00:00"))

    doc("scene_a", "scene", "active", [
        ("旧标题", "旧正文", {"date": "2026-09-01", "scene_cues": ["打雷"]}),
        ("下雨那天", "我们在楼下躲雨。\n## 后续\n后来买了伞。",
         {"date": "2026-09-01", "scene_cues": ["躲雨", "打雷"], "legacy_id": "072a3acc0706", "weimian_pinned": False,
          "tagged_entities": [{"x": 1}], "canonical_domain": "life", "importance": 7}),
    ])
    doc("scene_b", "scene", "archived", [("归档的", "不再提的事", {"date": "bad-date", "scene_cues": "单个cue"})])
    doc("scene_self", "scene", "active", [("我是谁", "身份入口", {"date": "2026-07-01", "scene_cues": []})])
    doc("scene_new", "scene", "active", [("刚写的", "旧系统还没索引", {"date": "2026-10-31", "scene_cues": ["新"],
        "promoted_from_event": {"id": "event_old", "revision": 1, "body_sha256": "x"}})])
    doc("event_old", "event", "superseded", [("事件旧版", "旧", {"local_date": "2026-10-30", "importance": 3})])
    doc("event_new", "event", "active", [("事件新版", "新的事件正文", {"local_date": "2026-10-30", "body": "重复"})])
    doc("narr_1", "narrative", "active", [("叙事", "长篇", {})])
    s.execute("INSERT INTO weimian_protected_documents VALUES ('scene_self','我是谁','身份入口')")
    s.execute("INSERT INTO event_replacements VALUES ('event_old','event_new','x','{}')")
    rel = {"relation_type": "echoes", "reason": "都下雨", "accepted_at": "2026-10-03T00:00:00+00:00"}
    s.execute("INSERT INTO scene_relations VALUES ('r1','linker','scene_self','scene_a','active',1,?)", (json.dumps(rel),))
    s.execute("INSERT INTO scene_relations VALUES ('r2','linker','scene_a','scene_self','active',1,?)", (json.dumps(rel),))
    s.execute("INSERT INTO scene_relations VALUES ('r3','linker','scene_a','scene_b','active',0,?)", (json.dumps(rel),))
    s.execute("INSERT INTO personal_records VALUES ('event_mailbox','event_new','event_new',?,2,0,'t','2026-10-31T01:00:00+00:00')",
              (json.dumps({"status": "approved"}),))
    s.execute("INSERT INTO personal_records VALUES ('favorite','scene_a','scene_a','{}',1,0,'t','t')")
    s.execute("INSERT INTO raw_events VALUES (7,'gateway','m7','h','user','下雨了','2026-10-30T08:00:00+00:00','t','','main','ayu-home','{}')")
    s.execute("INSERT INTO raw_events VALUES (8,'gateway','m8','h','assistant','我在','2026-10-30T16:00:05+08:00','t','','main-reroll-0123456789abcdef','ayu-home','{\"model\":\"m\"}')")
    for row in [(9, "别的会话里同一时间", "other", "2026-10-30T08:01:00+00:00"),
                (10, "两小时后", "main", "2026-10-30T10:00:00+00:00"),
                (11, "五分钟后接着聊", "main", "2026-10-30T08:05:00Z")]:
        s.execute("INSERT INTO raw_events VALUES (?,'gateway','m','h','user',?,?,'t','',?,'ayu-home','{}')",
                  (row[0], row[1], row[3], row[2]))
    # metadata 的 id 是旧系统另一套编号（真实库里和 raw_events.id 对不上），要按 message_id 对
    ev = {"id": 9, "role": "user", "content": "下雨了", "created_at": "2026-10-30T08:00:00+00:00",
          "session_id": "main", "message_id": "m7"}
    s.execute("INSERT INTO evidence_bindings VALUES ('b1','event_new','src1',1,?)", (json.dumps(ev),))
    gone = {**ev, "id": 7, "content": "原话库里没有这句", "message_id": "m-missing"}
    s.execute("INSERT INTO evidence_bindings VALUES ('b2','event_new','src2',0,?)", (json.dumps(gone),))
    s.execute("INSERT INTO injection_debug VALUES (1,'main','r','2026-10-30T08:00:01+00:00',?)",
              (json.dumps({"injected_bucket_ids": ["scene:scene_a", "scene:gone"]}),))
    s.execute("INSERT INTO injection_debug VALUES (2,'main','r','2026-10-30T09:00:00+00:00','{}')")
    s.execute("INSERT INTO index_outbox VALUES (1,'scene_new')")
    s.execute("INSERT INTO raw_processing VALUES (8,'weimian-reroll-superseded','skipped')")
    s.execute("INSERT INTO raw_processing VALUES (7,'legacy','archived_only')")
    s.execute("INSERT INTO historical_works VALUES ('dream1','dream','梦','梦见下雨')")
    s.execute("INSERT INTO persona_events VALUES (1,'开心')")
    s.execute("INSERT INTO persona_session_state VALUES ('p','main','开心')")
    s.execute("INSERT INTO background_state VALUES ('deployment_settings', '{\"api_key\":\"sk-secret\"}')")
    s.commit()
    s.close()

    x = sqlite3.connect(idx)
    x.executescript("""
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE vectors (id TEXT PRIMARY KEY, embedding TEXT, dimension INTEGER);
    CREATE TABLE passages (document_id TEXT, ordinal INTEGER, stamp TEXT, start_offset INTEGER, end_offset INTEGER,
                           text TEXT, embedding TEXT, dimension INTEGER, origin TEXT, PRIMARY KEY (document_id, ordinal));
    """)
    x.execute("INSERT INTO settings VALUES ('embedding_profile', ?)",
              (json.dumps({"model": "Qwen/Qwen3-Embedding-8B", "document_instruction": ""}),))
    x.execute("INSERT INTO vectors VALUES ('scene_a', ?, 4)", (vec(1, 0, 0, 0),))
    x.execute("INSERT INTO vectors VALUES ('event_new', ?, 4)", (vec(0, 2, 0, 0),))   # 没归一化的也要能用
    x.execute("INSERT INTO vectors VALUES ('scene_new', ?, 4)", (vec(0, 0, 1, 0),))   # 旧系统队列里，不该用
    x.execute("INSERT INTO passages VALUES ('scene_self',0,'s',0,10,'身份入口第一段',?,4,'legacy')", (vec(0, 0, 0, 1),))
    x.execute("INSERT INTO passages VALUES ('scene_self',1,'s',8,20,'第二段',NULL,NULL,'legacy')")
    x.commit()
    x.close()
    return db, idx
