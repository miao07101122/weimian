"""从旧系统只读导入，生成一个新的记忆库文件。可以反复跑。

  sudo .venv/bin/python -m weimian_memory.importer \\
      --out data_private/weimian-memory.sqlite3 [--replace] [--cue-cache eval/cache_private/cache.sqlite3]

- 旧系统的库和向量索引都用只读方式打开，各自在一个读事务里读完（同一时刻的快照）。
- 先写到临时文件，全部成功再改名；--replace 才覆盖已有文件。
- 向量直接复用旧系统算好的（同一个模型、同一种正文），不调模型、不花钱。
  旧系统队列里还没处理完的记忆不拿旧向量，放进 vector_pending 以后再算。
- 不导入设置、密钥、模型配置。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import time
import sys
from array import array
from collections import Counter
from contextlib import closing
from pathlib import Path

from . import store
from .text import fts_text
from .vectors import normalize, queue, source_hash, to_blob

LEGACY_DB = Path(os.environ.get("WEIMIAN_LEGACY_DB", "legacy.db"))
LEGACY_INDEX = Path(os.environ.get("WEIMIAN_LEGACY_INDEX", "index.sqlite"))
EMBED_MODEL = "Qwen/Qwen3-Embedding-8B"
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SYMMETRIC = {"echoes", "contrasts_with", "related", "conflicts"}
# 这些旧系统元数据很占地方，新系统用不上
DROP_META = {"body", "tagged_entities", "entity_input_hash", "entity_extraction_version", "entity_rejected_count",
             "entity_materials_truncated", "operit_tagging_model", "operit_tagging_status", "import_source_hash",
             "fingerprint", "scene_cues", "date", "local_date"}
# 原样存档、以后的步骤再用的表（不含 deployment_settings 等带密钥的配置）
ARCHIVE_TABLES = {
    "diary_entries": "id",
    "diaries": "id",
    "weimian_protected_documents": "id",
}


def ro(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("BEGIN")  # 整个导入读同一个快照
    return conn


def copy_live(path: Path, out: Path, pages: int = 256) -> None:
    """一小段一小段地拷一个正在用的 SQLite（backup API）。

    旧系统的向量索引 index.sqlite 不是 WAL：读事务拿着共享锁的时候旧系统写不进去，
    写失败会被它当成"配置错误"把索引暂停。所以先这样拷一份，导入只读拷贝，每段只锁一下。
    """
    src = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=30)
    dst = sqlite3.connect(out)
    try:
        src.backup(dst, pages=pages, sleep=0.02, progress=lambda status, remaining, total: time.sleep(0.005))
    finally:
        src.close()
        dst.close()
    os.chmod(out, 0o600)


def load_cue_cache(path: Path | None) -> sqlite3.Connection | None:
    if not path or not path.exists():
        return None
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def cached_cue(cache: sqlite3.Connection | None, cue: str) -> array | None:
    """eval/compare_retrieval.py 的缓存：键 = sha256(模型 \\0 文本)，值 = 归一化 float32。"""
    if cache is None:
        return None
    key = hashlib.sha256(f"{EMBED_MODEL}\0{cue[:6000]}".encode()).hexdigest()
    row = cache.execute("SELECT v FROM vec WHERE k=?", (key,)).fetchone()
    if not row:
        return None
    v = array("f")
    v.frombytes(row[0])
    return v


def cues_of(meta: dict) -> list[str]:
    raw = meta.get("scene_cues") or []
    raw = [raw] if isinstance(raw, str) else raw
    return list(dict.fromkeys(str(c).strip() for c in raw if str(c).strip()))


def promoted_from(meta: dict) -> str | None:
    """旧系统存的是 {"id": event_id, "revision": n, "body_sha256": …}。"""
    value = meta.get("promoted_from_event")
    if isinstance(value, dict):
        value = value.get("id")
    return str(value) if value else None


def date_of(meta: dict) -> str:
    value = str(meta.get("date") or meta.get("local_date") or "")[:10]
    return value if DATE.match(value) else ""


def run(legacy_db: Path, legacy_index: Path, out: Path, *, replace: bool = False,
        cue_cache: Path | None = None) -> dict:
    if out.exists() and not replace:
        raise SystemExit(f"{out} 已存在；要覆盖加 --replace")
    wal = Path(str(out) + "-wal")
    if wal.exists() and wal.stat().st_size:
        raise SystemExit(f"{out} 还有没合并的 WAL，可能正在被服务使用；先停服务")
    tmp = out.with_name(out.name + ".importing")
    index_copy = out.with_name(out.name + ".legacy-index")
    for suffix in ("", "-wal", "-shm"):
        Path(str(tmp) + suffix).unlink(missing_ok=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    counts: Counter = Counter()
    try:
        store.init(tmp)
        os.chmod(tmp, 0o600)
        copy_live(legacy_index, index_copy)
        with closing(ro(legacy_db)) as src, closing(ro(index_copy)) as idx, \
                closing(store.connect(tmp)) as dst:
            cache = load_cue_cache(cue_cache)
            try:
                dst.execute("BEGIN")
                import_memories(src, dst, counts)
                import_vectors(src, idx, dst, cache, counts)
                import_rest(src, dst, counts)
                for key, value in (("imported_from", str(legacy_db)), ("imported_at", store.now()),
                                   ("import_counts", store.dumps(dict(counts))), ("vector_generation", "1")):
                    dst.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))
                dst.commit()
            finally:
                if cache is not None:
                    cache.close()
            check(src, dst, counts)
        with closing(sqlite3.connect(tmp)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("新库 quick_check 没过")
        os.replace(tmp, out)
    finally:
        index_copy.unlink(missing_ok=True)
        for suffix in ("", "-wal", "-shm"):
            Path(str(tmp) + suffix).unlink(missing_ok=True)
    return dict(counts)


def import_memories(src: sqlite3.Connection, dst: sqlite3.Connection, counts: Counter) -> None:
    protected = {r[0] for r in src.execute("SELECT id FROM weimian_protected_documents")}
    replaced = dict(src.execute("SELECT predecessor_id, successor_id FROM event_replacements").fetchall())
    for d in src.execute("SELECT d.*, r.title, r.body_md, r.metadata_json FROM documents d "
                         "JOIN revisions r ON r.document_id=d.id AND r.number=d.revision ORDER BY d.id"):
        meta = json.loads(d["metadata_json"] or "{}")
        if d["kind"] == "narrative" or d["lifecycle"] == "deleted":
            dst.execute("INSERT INTO archive VALUES (?,?,?)", ("legacy_" + d["kind"], d["id"],
                        store.dumps({k: d[k] for k in d.keys()})))
            counts["archive_" + d["kind"]] += 1
            continue
        status = {"active": "active", "archived": "archived", "superseded": "superseded"}[d["lifecycle"]]
        cues = cues_of(meta) if d["kind"] == "scene" else []
        extra = {k: v for k, v in meta.items() if k not in DROP_META and not k.startswith("legacy_")}
        importance = meta.get("importance")
        dst.execute(
            "INSERT INTO memories (id, kind, status, title, body, date, cues, importance, pinned, source_event_id,"
            " replaced_by, revision, origin, extra, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (d["id"], d["kind"], status, d["title"].strip(), d["body_md"], date_of(meta), store.dumps(cues),
             importance if isinstance(importance, int) else None,
             int(bool(meta.get("weimian_pinned")) or d["id"] in protected),
             promoted_from(meta), replaced.get(d["id"]) if status == "superseded" else None,
             d["revision"], "legacy-import", store.dumps(extra), d["created_at"], d["updated_at"]))
        dst.execute("INSERT INTO memory_terms VALUES (?,?,?,?)",
                    (d["id"], fts_text(d["title"]), fts_text(d["body_md"]), fts_text(" ".join(cues))))
        legacy = meta.get("legacy_id")
        if legacy:
            dst.execute("INSERT OR IGNORE INTO aliases VALUES (?,?)", (str(legacy), d["id"]))
        counts[f"{d['kind']}_{status}"] += 1

    for r in src.execute("SELECT * FROM revisions ORDER BY document_id, number"):
        if not dst.execute("SELECT 1 FROM memories WHERE id=?", (r["document_id"],)).fetchone():
            continue
        meta = json.loads(r["metadata_json"] or "{}")
        dst.execute("INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?)",
                    (r["document_id"], r["number"], r["title"], r["body_md"],
                     store.dumps({"date": date_of(meta), "cues": cues_of(meta)}), "", "legacy", r["recorded_at"]))
        counts["revisions"] += 1

    for r in src.execute("SELECT * FROM scene_relations WHERE active=1"):
        meta = json.loads(r["metadata_json"] or "{}")
        kind = meta.get("relation_type") or "related"
        a, b = r["source_scene_id"], r["target_scene_id"]
        if kind in SYMMETRIC and b < a:
            a, b = b, a
        dst.execute("INSERT OR IGNORE INTO relations VALUES (?,?,?,?,?,?)",
                    (a, b, kind, str(meta.get("reason") or "")[:500], "legacy:" + r["origin"],
                     meta.get("accepted_at") or store.now()))
        counts["relations"] += 1

    for r in src.execute("SELECT key, payload_json, revision, updated_at FROM personal_records WHERE scope='event_mailbox'"):
        value = json.loads(r["payload_json"])
        if value.get("status") in ("approved", "completed", "removed"):
            dst.execute("INSERT INTO mailbox (event_id, status, scene_id, revision, updated_at) VALUES (?,?,?,?,?)",
                        (r["key"], value["status"], value.get("scene_id"), r["revision"], r["updated_at"]))
            counts["mailbox_" + value["status"]] += 1

    # 证据对应哪条原话：metadata 里的 message_id = raw_events.source_event_id（metadata 的 id 是旧系统另一套编号，
    # 不是 raw_events.id；11-01 发现之前按 id 对，3380 条全对错了）。对上了还要正文一样才算。
    by_source: dict[str, list] = {}
    for r in src.execute("SELECT id, source_event_id, text FROM raw_events"):
        by_source.setdefault(r["source_event_id"], []).append((r["id"], r["text"]))
    for b in src.execute("SELECT id, document_id, active, metadata_json FROM evidence_bindings"):
        meta = json.loads(b["metadata_json"])
        message_id = str(meta.get("message_id") or "")
        same = [i for i, text in by_source.get(message_id, []) if text == (meta.get("content") or "")]
        raw_id = same[0] if len(same) == 1 else None
        counts["evidence_matched" if raw_id is not None else "evidence_unmatched"] += 1
        dst.execute("INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (b["id"], b["document_id"], meta.get("role") or "", meta.get("content") or "",
                     meta.get("created_at") or "", store.epoch(meta.get("created_at")),
                     store.base_session(meta.get("session_id") or ""), message_id, raw_id, b["active"]))
        counts["evidence"] += 1


def parse_vector(text: str, dimension: int) -> array:
    values = json.loads(text)
    if len(values) != dimension:
        raise ValueError("向量维度不对")
    return normalize(values)


def import_vectors(src: sqlite3.Connection, idx: sqlite3.Connection, dst: sqlite3.Connection,
                   cache: sqlite3.Connection | None, counts: Counter) -> None:
    profile = json.loads(idx.execute("SELECT value FROM settings WHERE key='embedding_profile'").fetchone()[0])
    if profile.get("model") != EMBED_MODEL or profile.get("document_instruction"):
        raise SystemExit(f"旧系统向量模型不是预期的 {EMBED_MODEL}，不能直接复用")
    behind = {r[0] for r in src.execute("SELECT DISTINCT document_id FROM index_outbox")}
    for m in dst.execute("SELECT id, kind, body, cues FROM memories ORDER BY id").fetchall():
        memory_id, cues = m["id"], json.loads(m["cues"])
        if memory_id in behind:  # 旧系统还没更新完这条，旧向量可能对不上
            queue(dst, memory_id)
            counts["vectors_queued_behind"] += 1
            continue
        got = 0
        row = idx.execute("SELECT embedding, dimension FROM vectors WHERE id=?", (memory_id,)).fetchone()
        if row:
            dst.execute("INSERT INTO vectors VALUES (?,?,?,?,?)",
                        (memory_id, 0, "", "", to_blob(parse_vector(row[0], row[1]))))
            got += 1
            counts["vectors_doc"] += 1
        for p in idx.execute("SELECT ordinal, text, embedding, dimension FROM passages "
                             "WHERE document_id=? AND embedding IS NOT NULL ORDER BY ordinal", (memory_id,)):
            dst.execute("INSERT INTO vectors VALUES (?,?,?,?,?)",
                        (memory_id, p["ordinal"] + 1, p["text"], "", to_blob(parse_vector(p["embedding"], p["dimension"]))))
            got += 1
            counts["vectors_passage"] += 1
        missing_cue = False
        for i, cue in enumerate(cues):
            v = cached_cue(cache, cue)
            if v is None:
                missing_cue = True
                continue
            dst.execute("INSERT INTO vectors VALUES (?,?,?,?,?)", (memory_id, -(i + 1), cue, "", to_blob(v)))
            counts["vectors_cue"] += 1
        if got:
            dst.execute("INSERT INTO vector_state VALUES (?,?,?)",
                        (memory_id, source_hash(m["kind"], m["body"], cues), store.now()))
        if not got or missing_cue:
            queue(dst, memory_id)  # 指纹对得上时只补缺的 cue
            counts["vectors_queued_cue" if got else "vectors_queued_missing"] += 1


def import_rest(src: sqlite3.Connection, dst: sqlite3.Connection, counts: Counter) -> None:
    for r in src.execute("SELECT * FROM raw_events ORDER BY id"):
        extra = json.loads(r["metadata_json"] or "{}")
        extra.update(client=r["client"], conversation_id=r["conversation_id"])
        if store.base_session(r["session_id"]) != r["session_id"]:
            extra["original_session"] = r["session_id"]
        ts = store.epoch(r["created_at"])
        if ts is None:
            raise RuntimeError(f"原话 {r['id']} 的时间解析不了")
        dst.execute("INSERT INTO raw_messages VALUES (?,?,?,?,?,?,?,?,?)",
                    (r["id"], store.base_session(r["session_id"]), r["role"], r["text"], r["created_at"], ts,
                     r["source"], r["source_event_id"],
                     store.dumps({k: v for k, v in extra.items() if v not in ("", None)})))
        counts["raw_messages"] += 1

    # 重 roll 被替换掉的回复，整理 Event 时不用
    if src.execute("SELECT 1 FROM sqlite_master WHERE name='raw_processing'").fetchone():
        for (raw_id,) in src.execute("SELECT raw_id FROM raw_processing WHERE outcome='skipped'"):
            changed = dst.execute("UPDATE raw_messages SET extra=json_set(extra, '$.superseded', json('true')) WHERE id=?",
                                  (raw_id,)).rowcount
            counts["raw_superseded"] += changed

    known = {r[0] for r in dst.execute("SELECT id FROM memories")}
    for r in src.execute("SELECT session_id, created_at, payload_json FROM injection_debug ORDER BY id"):
        for ref in json.loads(r["payload_json"]).get("injected_bucket_ids") or []:
            memory_id = str(ref).split(":", 1)[-1]
            if memory_id in known:
                dst.execute("INSERT INTO hits (memory_id, kind, session, at) VALUES (?,?,?,?)",
                            (memory_id, "recall", r["session_id"] or "", r["created_at"]))
                counts["hits_recall"] += 1

    for table, key in ARCHIVE_TABLES.items():
        for i, r in enumerate(src.execute(f'SELECT * FROM "{table}"')):
            dst.execute("INSERT INTO archive VALUES (?,?,?)",
                        (table, str(r[key]) if key else str(i), store.dumps({k: r[k] for k in r.keys()})))
            counts["archive_" + table] += 1


def check(src: sqlite3.Connection, dst: sqlite3.Connection, counts: Counter) -> None:
    """导入完核对条数，对不上就失败（临时文件不会改名成正式库）。"""
    def one(conn, sql):
        return conn.execute(sql).fetchone()[0]
    pairs = {
        "记忆": (one(src, "SELECT count(*) FROM documents WHERE kind IN ('scene','event') AND lifecycle!='deleted'"),
                 one(dst, "SELECT count(*) FROM memories")),
        "修订": (one(src, "SELECT count(*) FROM revisions r JOIN documents d ON d.id=r.document_id "
                         "WHERE d.kind IN ('scene','event') AND d.lifecycle!='deleted'"),
                 one(dst, "SELECT count(*) FROM revisions")),
        "原话": (one(src, "SELECT count(*) FROM raw_events"), one(dst, "SELECT count(*) FROM raw_messages")),
        "证据": (one(src, "SELECT count(*) FROM evidence_bindings"), one(dst, "SELECT count(*) FROM evidence")),
        "沉淀": (one(src, "SELECT count(*) FROM personal_records WHERE scope='event_mailbox'"),
                 one(dst, "SELECT count(*) FROM mailbox")),
        "关键词": (one(dst, "SELECT count(*) FROM memories"), one(dst, "SELECT count(*) FROM memory_terms")),
    }
    bad = {k: v for k, v in pairs.items() if v[0] != v[1]}
    no_vector = one(dst, "SELECT count(*) FROM memories m WHERE NOT EXISTS (SELECT 1 FROM vectors v "
                         "WHERE v.memory_id=m.id AND v.part>=0) AND NOT EXISTS (SELECT 1 FROM vector_pending p "
                         "WHERE p.memory_id=m.id)")
    if no_vector:
        bad["没向量也没排队"] = (0, no_vector)
    wrong = one(dst, "SELECT count(*) FROM evidence e JOIN raw_messages r ON r.id=e.raw_id WHERE r.text != e.text")
    if wrong:
        bad["证据和原话正文对不上"] = (0, wrong)
    counts.update({"check_" + k: v[1] for k, v in pairs.items()})
    if bad:
        raise RuntimeError("导入核对没过：" + "，".join(f"{k} 旧系统 {a} / 新库 {b}" for k, (a, b) in bad.items()))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="从旧系统只读导入记忆")
    parser.add_argument("--legacy-db", type=Path, default=LEGACY_DB)
    parser.add_argument("--legacy-index", type=Path, default=LEGACY_INDEX)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--replace", action="store_true")
    parser.add_argument("--cue-cache", type=Path)
    args = parser.parse_args(argv)
    counts = run(args.legacy_db, args.legacy_index, args.out, replace=args.replace, cue_cache=args.cue_cache)
    print(json.dumps(counts, ensure_ascii=False, indent=1, sort_keys=True))


if __name__ == "__main__":
    sys.exit(main())
