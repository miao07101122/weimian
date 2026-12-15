"""原话检索、日期记号、整理没收的、召回去重、像但冲突、整理体检（11-22）。全部用假的向量/重排/模型，不花钱。"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from weimian_memory import archive, duplicates, organize as org, rawindex, recall, store
from weimian_memory.llm import FakeLLM
from tests.tool_helpers import call, make

BJ = timezone(timedelta(hours=8))
TODAY = date(2026, 11, 22)


def t(day: str, hm: str) -> float:
    return datetime.fromisoformat(f"2026-{day}T{hm}:00+08:00").timestamp()


def raw(path, rows):
    """rows: (session, role, text, ts[, extra])；不经过 archive，模拟导入/补录进来的。返回 id 列表。"""
    out = []
    with store.transaction(path) as conn:
        for r in rows:
            session, role, text, ts = r[:4]
            extra = r[4] if len(r) > 4 else {}
            out.append(conn.execute("INSERT INTO raw_messages (session, role, text, at, ts, source, message_id, extra) "
                                    "VALUES (?,?,?,?,?,?,?,?)", (session, role, text, datetime.fromtimestamp(ts, timezone.utc)
                                                                 .isoformat(), ts, "test", "", json.dumps(extra))).lastrowid)
    return out


def db(tmp_path):
    path = tmp_path / "m.sqlite3"
    store.init(path)
    return path


# ---------- 原话索引 ----------

def test_archive_indexes_on_write_and_sync_catches_imports(tmp_path):
    path = db(tmp_path)
    got = archive.record(path, "main", "turn1", "今天去楼下的蜜雪冰城买了柠檬水", "柠檬水酸不酸", now=t("11-04", "20:00"))
    with store.reading(path) as conn:
        assert {r[0] for r in conn.execute("SELECT rowid FROM raw_terms")} == {got["user"], got["assistant"]}
        dates = conn.execute("SELECT dates FROM raw_terms WHERE rowid=?", (got["user"],)).fetchone()[0]
    assert dates == "d20261104 m202611 y2026"
    raw(path, [("main", "user", "周末想去爬泰山", t("11-05", "10:00"))])
    assert rawindex.search(path, "泰山", today=TODAY)["found"] == 0         # 导入的还没进索引
    assert rawindex.sync(path) == 1 and rawindex.sync(path) == 0
    assert rawindex.search(path, "泰山", today=TODAY)["found"] == 1


def test_said_search_brings_context_and_owner_memory(tmp_path):
    path = db(tmp_path)
    ids = raw(path, [("main", "user", "早上好", t("11-04", "08:00")),
                     ("main", "assistant", "早，昨晚睡得怎么样", t("11-04", "08:01")),
                     ("main", "user", "我室友小鹿今天过生日，我给她买了草莓蛋糕", t("11-04", "08:02")),
                     ("main", "assistant", "草莓蛋糕她肯定喜欢", t("11-04", "08:03")),
                     ("main", "user", "希望吧", t("11-04", "08:04")),
                     ("main", "user", "去上课了", t("11-04", "08:05")),
                     ("main", "user", "隔天的话", t("11-05", "08:05")),
                     ("other", "user", "别的会话里也说小鹿", t("11-04", "08:02"))])
    rawindex.sync(path)
    with store.transaction(path) as conn:      # 第 3 句是 scene_x 的原话证据（11-22 起证据挂在 Scene 自己身上）
        conn.execute("INSERT INTO memories (id, kind, status, title, body, origin, created_at, updated_at) "
                     "VALUES ('scene_x','scene','active','小鹿生日','正文','test',?,?)", (store.now(), store.now()))
        conn.execute("INSERT INTO evidence (id, memory_id, role, text, raw_id) VALUES ('e1','scene_x','user','…',?)", (ids[2],))
    out = rawindex.search(path, "小鹿生日蛋糕", today=TODAY, names={"user_name": "小满", "ai_name": "阿澈"})
    first = out["items"][0]
    assert first["session"] == "main"
    assert [l["raw_id"] for l in first["lines"]] == ids[:5]            # 前后各两句，按时间排，隔天的不带
    assert [l["raw_id"] for l in first["lines"] if l.get("hit")] == [ids[2]]
    assert first["lines"][2]["speaker"] == "小满" and first["lines"][3]["speaker"] == "阿澈"
    assert first["memories"] == [{"id": "scene:scene_x", "title": "小鹿生日"}]
    other = rawindex.search(path, "小鹿", today=TODAY)
    assert {i["session"]: i["memories"] for i in other["items"]}["other"] == "这几句还没整理进记忆"
    assert rawindex.search(path, "小鹿", sessions=["other"], today=TODAY)["found"] == 1


def test_said_search_by_date_words(tmp_path):
    path = db(tmp_path)
    raw(path, [("main", "user", "今天去看了银杏", t("11-04", "15:00")),
               ("main", "user", "今天去看了银杏", t("11-06", "15:00")),
               ("main", "user", "凌晨还没睡", t("11-05", "01:00"))])
    rawindex.sync(path)
    assert rawindex.parse("11月4号聊了啥", TODAY)[1] == ["d20261104"]
    assert rawindex.parse("上周三看银杏", TODAY) == (["看银", "银杏"], ["d20261111"])
    out = rawindex.search(path, "11月4号看银杏", today=TODAY)
    assert out["found"] == 1 and out["items"][0]["from"].startswith("2026-11-04")
    only_day = rawindex.search(path, "11月5号聊了啥", today=TODAY)       # 只给日子：那天的话
    assert only_day["found"] == 1 and only_day["items"][0]["lines"][0]["text"] == "凌晨还没睡"
    assert rawindex.search(path, "银杏", today=TODAY, date_from="2026-11-05")["found"] == 1   # 筛选也认
    assert rawindex.search(path, "银杏", today=TODAY, date_to="2026-11")["found"] == 2


def test_said_search_skips_superseded_and_background_output(tmp_path):
    path = db(tmp_path)
    raw(path, [("main", "assistant", "旧回复说到奶茶", t("11-04", "10:00"), {"superseded": True}),
               ("main", "assistant", '{"action":"chat","thought":"她想喝奶茶"}', t("11-04", "10:01")),
               ("main", "user", "想喝奶茶", t("11-04", "10:02"))])
    rawindex.sync(path)
    out = rawindex.search(path, "奶茶", today=TODAY)
    assert out["found"] == 1 and [l["text"] for l in out["items"][0]["lines"]] == ["想喝奶茶"]


def test_memory_index_has_date_terms(tmp_path):
    from weimian_memory import memories
    tools = make(tmp_path)
    with store.transaction(tools.path) as conn:   # 导入的库要跑一次 rawindex --memories（这里直接重建这条）
        memories.reindex(conn, "scene_a")
    with store.reading(tools.path) as conn:
        hit = conn.execute("SELECT memory_id FROM memory_terms WHERE memory_terms MATCH '\"d20260901\"'").fetchall()
    assert [r[0] for r in hit] == ["scene_a"]


def test_search_tool_has_said_channel(tmp_path):
    tools = make(tmp_path)
    raw(tools.path, [("main", "user", "我们在楼下躲雨，伞忘带了", t("09-01", "18:00"))])
    out = call(tools, "search", {"query": "楼下躲雨"})
    assert out["found"]["原话"] >= 1 and any(l.get("hit") for s in out["said"] for l in s["lines"])
    assert "said" not in call(tools, "search", {"query": "楼下躲雨", "said": False})
    assert "said" not in call(tools, "search", {"query": "楼下躲雨", "moods": ["开心"]})   # 用了记忆才有的筛选就不搜原话


# ---------- 整理没收的 ----------

def test_dropped_candidates_are_recorded_and_shown(tmp_path):
    from weimian_memory.web import pages_more, views
    path = db(tmp_path)
    t0 = t("10-30", "20:00")
    rows = [("ayu-home-main", "user" if i % 2 == 0 else "assistant", f"第{i}句关于下雨天去买伞的事情说得比较长一点", t0 + i * 60)
            for i in range(6)]
    rows[0] = ("ayu-home-main", "user", "晚安", t0)
    rows[1] = ("ayu-home-main", "assistant", "晚安", t0 + 60)
    ids = raw(path, rows)
    keep = {"action": "new", "title": "下雨买伞", "body": "她说下雨了。", "evidence": [3, 4, 5],
            "threads": [{"name": "没有这条线"}]}
    bye = {"action": "new", "title": "晚安", "body": "互道晚安。", "evidence": [1, 2]}
    llm = FakeLLM(json.dumps({"events": [keep, bye]}, ensure_ascii=False))
    got = asyncio.run(org.run(path, llm, ["ayu-home-main"], since=t0 - 60, now=t0 + 86400))
    assert got["done"] == 1 and len(got["events"]) == 1
    o = views.organize_view(path)
    reasons = {d["reason"]: d for d in o["dropped"]}
    assert set(reasons) == {"原话太少", "线索名不认识"}
    assert [s["text"] for s in reasons["原话太少"]["said"]] == ["晚安", "晚安"]
    with store.reading(path) as conn:
        assert json.loads(conn.execute("SELECT raw_ids FROM organize_drops WHERE reason='原话太少'").fetchone()[0]) == ids[:2]

    class Names:
        ai, user = "阿澈", "小满"

        def speaker(self, role):
            return self.user if role == "user" else self.ai

    class Ctx:
        names, badges = Names(), {}
    html = pages_more.organize(Ctx(), o, configured=True)
    assert "整理时没收的" in html and "原话太少" in html and "没有这条线" in html


# ---------- 召回去重 ----------

def _row(kind, body, source=None):
    return {"kind": kind, "body": body, "source_event_id": source}


def test_recall_dedupe_keeps_scene():
    rows = {"e1": _row("event", "我们在楼下躲雨，后来买了伞"), "s1": _row("scene", "别的", "e1"),
            "e2": _row("event", "周末一起去爬泰山看日出，山顶好冷"), "s2": _row("scene", "周末一起去爬泰山看日出，山顶冷"),
            "e3": _row("event", "完全不相干的另一件事情")}
    kept, same = recall.dedupe(["e1", "e2", "s1", "e3", "s2"], rows)
    assert kept == ["s1", "s2", "e3"] and same == {"e1": "s1", "e2": "s2"}


# ---------- 像但冲突 ----------

def test_conflicts_rules():
    assert duplicates.conflicts("她现在大二，在准备六级", "她大三了，要实习") == ["年级：大二 和 大三"]
    assert duplicates.conflicts("她喜欢香菜", "她不喜欢香菜") == ["一条说喜欢香菜，一条说不喜欢"]
    assert duplicates.conflicts("她大三", "她大三，喜欢猫") == []


def test_scan_lists_similar_but_conflicting_pairs(tmp_path):
    tools = make(tmp_path)
    with store.transaction(tools.path) as conn:   # scene_new 和 scene_a 向量一样但隔了很久：不算重复，但说法冲突就列出来
        conn.execute("INSERT INTO vectors SELECT 'scene_new', 0, '', '', vector FROM vectors "
                     "WHERE memory_id='scene_a' AND part=0")
        conn.execute("UPDATE memories SET date='2026-01-01', body='她说自己大二' WHERE id='scene_new'")
        conn.execute("UPDATE memories SET body='她说自己大三' WHERE id='scene_a'")
    import weimian_memory.duplicates as d
    old = d.SAME_TOPIC
    d.SAME_TOPIC = 1.5                             # 让「很像」这条不成立，只靠冲突进列表
    try:
        assert d.scan(tools.path) == {"scenes": 2, "new_pairs": 1, "conflicts": 1}
    finally:
        d.SAME_TOPIC = old
    group = call(tools, "memory_stats", {"view": "duplicates"})["groups"][0]
    assert "大二" in group["conflicts"][0] and "conflict_note" in group


def test_old_duplicate_table_gets_note_column(tmp_path):
    path = tmp_path / "old.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE duplicate_pairs (a TEXT, b TEXT, score REAL, status TEXT, found_at TEXT, PRIMARY KEY (a, b))")
    conn.commit()
    conn.close()
    store.init(path)
    with store.reading(path) as c:
        assert "note" in {r[1] for r in c.execute("PRAGMA table_info(duplicate_pairs)")}


# ---------- 整理体检 ----------

def test_organize_quality_report(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))
    import organize_quality
    path = db(tmp_path)
    ids = raw(path, [("main", "user", f"第{i}句 价格 30 块", t("11-04", f"10:{i:02d}")) for i in range(8)])
    with store.transaction(path) as conn:
        for mid, title, body, ev in (("event_a", "买东西", "她说「第0句 价格 30 块」，花了 99 块。", [0, 1, 5, 7]),
                                     ("event_b", "买东西后续", "接着买。", [2, 3])):
            conn.execute("INSERT INTO memories (id, kind, status, title, body, date, origin, created_at, updated_at) "
                         "VALUES (?, 'event', 'active', ?, ?, '2026-11-04', 'organize', ?, ?)",
                         (mid, title, body, store.now(), store.now()))
            for n in ev:
                conn.execute("INSERT INTO evidence (id, memory_id, role, text, ts, session, raw_id) VALUES (?,?,?,?,?,?,?)",
                             (f"{mid}{n}", mid, "user", f"第{n}句 价格 30 块", t("11-04", f"10:{n:02d}"), "main", ids[n]))
    out = organize_quality.check(sqlite3.connect(path))
    assert out["events"] == 2
    assert out["ratios"]["证据断成 3 块以上"] == "1/2 (50%)"
    assert out["ratios"]["有原话没有的数字"] == "1/2 (50%)"
    assert out["ratios"]["引号对不上原话"] == "0/2 (0%)"
    assert out["same_day_similar_titles"] == 1
    worst = out["worst"][0]
    assert worst["id"] == "event_a" and worst["blocks"] == 3 and worst["odd_numbers"] == ["99"]


def test_literal_terms():
    assert recall.literal_terms("“阿澈”是谁") == ["阿澈"]
    assert recall.literal_terms("阿澈是谁啊") == ["阿澈"]
    for q in ("在吗", "晚安呀", "你爱我吗", "嗯嗯"):
        assert recall.literal_terms(q) == []
    assert recall.Policy().literal == 2          # 复测 9/10 vs 4/10，误召回没增加，默认开


def test_literal_terms_keep_names_and_her_words():
    cases = {"阿澈是谁来着": ["阿澈"], "林小舟是哪个游戏里的": ["林小舟"], "「不吃香菜」那次是怎么回事": ["不吃香菜"],
             "猫比人懂事是谁说的": ["猫比人懂事"], "楼下猫咪那次是怎么回事": ["楼下猫咪"],
             "你说雨天不出门是啥时候": ["雨天不出门"], "被小满带偏那个梗怎么来的": ["被小满带偏"],
             "我说我家猫要变得更胖了那次": ["家猫要变得更胖"], "说好一集剧就睡那天": ["一集剧就睡"],
             "“我是夜猫子”那次是怎么回事": ["我是夜猫子"]}
    for q, want in cases.items():
        assert recall.literal_terms(q) == want, q
    for q in ("在吗", "你在干嘛", "晚安呀"):
        assert recall.literal_terms(q) == []


def test_literal_phrase_match_and_relaxed_threshold(tmp_path):
    """短句/俗语按整串匹配（散开的两字词不算）；字面命中的记忆门槛放宽，送重排带命中的那几句原话。"""
    import dataclasses
    from tests.test_recall import CountingReranker, run
    tools = make(tmp_path)
    ids = raw(tools.path, [("main", "user", "我跟你说过雨天不出门的", t("10-01", "20:00")),
                           ("main", "assistant", "记住了", t("10-01", "20:01")),
                           ("main", "user", "雨天我没出门，晴天出门很多次", t("10-02", "20:00"))])   # 字散开，不算
    rawindex.sync(tools.path)
    with store.transaction(tools.path) as conn:
        conn.execute("INSERT INTO evidence (id, memory_id, role, text, raw_id, active) VALUES ('x1','scene_self','user','…',?,1)",
                     (ids[0],))
        conn.execute("INSERT INTO evidence (id, memory_id, role, text, raw_id, active) VALUES ('x2','scene_a','user','…',?,1)",
                     (ids[2],))
    from weimian_memory.search import Filters, allowed
    with store.reading(tools.path) as conn:
        ok = allowed(conn, Filters(statuses=("active",), unprompted=True))
        got = recall.literal(conn, "你说雨天不出门是啥时候", ok, {m: 1 for m in ok})
        assert got == [("scene_self", ids[0])]
        assert "她：我跟你说过雨天不出门的" in recall.literal_passage(conn, ids[0])
    tools.reranker = CountingReranker({"雨天不出门": 0.7})   # 0.7：过不了 0.85，过得了字面门槛 0.6
    off = run(tools, "你说雨天不出门是啥时候", policy=dataclasses.replace(recall.Policy(), literal=0))
    assert "scene:scene_self" not in off.selected
    on = run(tools, "你说雨天不出门是啥时候", policy=dataclasses.replace(recall.Policy(), literal=2))
    assert "scene:scene_self" in on.selected and on.detail["literal"] == {"scene_self": ids[0]}
    tools.reranker = CountingReranker({"雨天不出门": 0.5})
    assert "scene:scene_self" not in run(tools, "你说雨天不出门是啥时候",
                                         policy=dataclasses.replace(recall.Policy(), literal=2)).selected


def test_literal_skips_common_words(tmp_path, monkeypatch):
    tools = make(tmp_path)
    raw(tools.path, [("main", "user", f"今天天气不错{i}", t("10-01", f"20:{i:02d}")) for i in range(5)])
    rawindex.sync(tools.path)
    with store.transaction(tools.path) as conn:
        for i, rid in enumerate(r[0] for r in conn.execute("SELECT id FROM raw_messages").fetchall()):
            conn.execute("INSERT INTO evidence (id, memory_id, role, text, raw_id, active) VALUES (?, 'scene_a', 'user', '…', ?, 1)",
                         (f"w{i}", rid))
    from weimian_memory.search import Filters, allowed
    with store.reading(tools.path) as conn:
        ok = allowed(conn, Filters(statuses=("active",), unprompted=True))
        assert recall.literal(conn, "天气怎么样", ok, {m: 1 for m in ok})[0][0] == "scene_a"
        monkeypatch.setattr(recall, "COMMON_RAW", 3)
        assert recall.literal(conn, "天气怎么样", ok, {m: 1 for m in ok}) == []
