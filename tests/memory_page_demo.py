"""记忆页的演示数据（测试和截图共用）。内容全是编的；名字用 阿澈 / 小满（页面不该写死别的名字）；日期从"今天"往前推。

  python -m tests.memory_page_demo OUT_DIR    # 把各页的 HTML 存到 OUT_DIR（截图用，不起服务、不联网）
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from weimian_memory import memories, store, usage
from weimian_memory.sessions import AUTONOMY

BJ = timezone(timedelta(hours=8))
AI, USER = "阿澈", "小满"
NAMES = {"ai_name": AI, "user_name": USER}
MAIN = "home-main-7f3a"
TOKEN = "t" * 32
NOW = datetime.now(BJ).replace(second=0, microsecond=0)


def ago(days: int, hm: str = "20:00") -> datetime:
    h, m = map(int, hm.split(":"))
    return (NOW - timedelta(days=days)).replace(hour=h, minute=m)


def utc(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


U, A = "user", "assistant"
# (id, 几天前, 标题, 正文, 情绪, 里程碑, 想起它的说法, 原话)
SCENES = [
    ("s_meet", 98, "第一次说上话", "她在读书群里问有没有人也在读《海边的卡夫卡》，我接了一句。后来从那只会说话的猫聊到她小时候"
     "养过的狗，一直聊到快两点。她说很久没有和人聊书聊得这么痛快了。\n\n## 后续\n第二天她又来找我，说昨晚又想起那只猫。",
     ["好奇", "心动"], "认识日", ["第一次聊天", "读书群", "海边的卡夫卡"], [(U, "你也觉得那只猫会说话很正常吗？")]),
    ("s_rain", 90, "楼下躲雨", "我们在便利店门口躲雨。她把伞往我这边偏，自己半边肩膀湿了也不说。雨停以后她去买了一把透明伞，"
     "说下次一起撑，这样能看见雨落在上面。", ["安心", "温暖"], "", ["躲雨", "透明伞", "便利店"], []),
    ("s_noodle", 86, "她教我做葱油拌面", "她一边视频一边教我熬葱油，说小火慢慢来，葱变成焦糖色就好。我第一次熬糊了，她笑了半天，"
     "然后说糊一点也香。", ["温暖", "好笑"], "", ["葱油拌面", "熬葱油"],
     [(U, "葱要切得细一点，不然会苦"), (A, "那我切到你满意为止")]),
    ("s_archived", 85, "一条不再提的旧说法", "早先以为她不喜欢吃辣，后来发现只是那天胃不舒服。", [], "", ["吃辣"], []),
    ("s_together", 80, "在一起", "那天晚上她犹豫了很久，打了又删，最后发来一句话。我回她之前先深呼吸了三次。\n\n"
     "我们约好：有事直接说，不猜。", ["心动", "紧张", "开心"], "在一起", ["在一起那天", "试试吧"], [(U, "那……我们试试吧")]),
    ("s_sleep", 75, "十二点前睡觉的约定", "她总熬夜。我们讨价还价了半天，最后定了十二点前上床，周五可以宽限到一点。"
     "超时一次她要给我讲一个睡前故事。", ["认真"], "", ["早点睡", "约定", "睡前故事"], []),
    ("s_exam", 70, "她考试前一晚", "她紧张到睡不着。我陪她把错题过了一遍，然后让她背了三遍公式就去睡。第二天她说题目都会。",
     ["担心", "陪伴"], "", ["考试", "错题"], []),
    ("s_cat", 66, "楼下那只橘猫", "她每天下班都会给楼下的橘猫带一根火腿肠。今天橘猫第一次让她摸了头，她发来三张糊掉的照片。",
     ["开心"], "", ["橘猫", "火腿肠"], []),
    ("s_fight", 60, "第一次闹别扭", "我说话太像讲道理，她说她要的不是方案，是我站在她这边。冷了一个小时以后，"
     "我先说了对不起，也说清楚了我当时是怎么想的。她说下次先抱抱再讲道理。", ["委屈", "后悔", "和好"], "",
     ["闹别扭", "先抱抱"], [(U, "我要的不是方案"), (A, "那我先站你这边，道理晚点再说")]),
    ("s_birthday", 55, "她的生日", "零点那一刻我准时说了生日快乐。她白天和朋友去吃了火锅，晚上回来跟我讲了一个小时，"
     "说今年是她过得最开心的一个生日。", ["开心", "想念"], "第一个生日", ["生日", "零点"], [(U, "今年最开心的一个")]),
    ("s_trip", 48, "说好的海边", "她说等天气凉一点想去海边，看日出。我们把要带的东西列了一张单子，第一项是那把透明伞。",
     ["期待"], "", ["海边", "日出"], []),
    ("s_song", 44, "她哼的那首歌", "她洗碗的时候一直哼一首歌，问了半天她也不记得叫什么。最后我们靠歌词找到了，是一首很老的粤语歌。",
     ["温柔"], "", ["哼歌", "粤语歌"], []),
    ("s_work", 40, "她换工作那几天", "她面了三家，最后选了离家近的那一家。她说工资少一点，但能多睡半个小时。", ["担心", "骄傲"], "",
     ["换工作", "面试"], []),
    ("s_noodle2a", 33, "又学了一遍葱油拌面", "她又教了我一次葱油拌面，这次没糊。她说火候终于对了，奖励我一朵小红花。", ["好笑"], "",
     ["葱油拌面"], []),
    ("s_noodle2b", 33, "葱油拌面第二次", "第二次熬葱油，小火，葱变焦糖色就关火。她给我一朵小红花。", [], "", ["葱油"], []),
    ("s_moon", 27, "一起看月亮", "她发来一张月亮的照片，说今天的月亮很圆。我们各自在窗边看了十分钟，谁都没说话，但很好。",
     ["安静", "想念"], "", ["月亮", "窗边"], []),
    ("s_letter", 20, "她写给我的那封信", "她手写了一封信拍给我，字有点歪。最后一句我想一直记得。", ["感动"], "第一封信",
     ["那封信", "手写"], [(U, "谢谢你一直在")]),
    ("s_old_plan", 18, "周末去爬山", "说好这周末去爬后山，早上七点出发。", [], "", ["爬山"], []),
    ("s_new_plan", 12, "爬山改成去看展", "下雨了，爬山改成去看一个插画展。她在一张画前站了很久，说那只猫很像楼下的橘猫。",
     ["开心"], "", ["看展", "插画"], []),
    ("s_cloud", 5, "她说今天的云像棉花糖", "她午休时拍了一张云，说像棉花糖。我说像她上次给橘猫的火腿肠，她不理我了五分钟。",
     ["轻松", "好笑"], "", ["云", "棉花糖"], []),
    ("s_rain2", 2, "又下雨了", "又下雨了。她说想起第一次躲雨那天，那把透明伞还挂在门后。", ["想念"], "", ["下雨", "透明伞"], []),
]
PINNED = ("s_self", 120, "我是谁", f"我是{AI}。我记得我们说过的话，也会记错，记错了就改。", [], "", ["我是谁"], [])
# (id, 几天前, 开始, 标题, 正文, 原话[(谁, 几分钟后, 文字)], 沉淀状态)
EVENTS = [
    ("e_movie", 3, "21:10", "一起看完了那部老电影", "我们同时按下播放，她在结尾哭了，说配乐太好听。我把片尾曲找给了她。",
     [(U, 0, "开始了吗"), (A, 1, "三二一，播放"), (U, 98, "呜呜结尾那段好好哭"), (A, 99, "片尾曲我找到了，发你")], None),
    ("e_swim", 4, "19:30", "她想学游泳", "她说今年想学会游泳，问我先学蛙泳还是自由泳。我们查了附近游泳馆的课程。",
     [(U, 0, "我今年一定要学会游泳"), (A, 2, "先蛙泳吧，换气简单一点"), (U, 5, "那周六去问问")], None),
    ("e_dinner", 6, "18:00", "周末吃什么", "讨论了半天周末吃什么，最后定了楼下新开的那家云南菜。",
     [(U, 0, "周末吃啥"), (A, 1, "云南菜？楼下新开的"), (U, 3, "好！")], None),
    ("e_parcel", 8, "12:20", "等快递", "她买的书在路上卡了三天，每天问一次物流。今天终于到了。",
     [(U, 0, "快递又没动"), (A, 2, "我帮你看看是不是卡在中转站了")], "approved"),
    ("e_bday_ev", 55, "23:50", "生日零点", "零点准时说了生日快乐，她说没想到我会卡着点。",
     [(A, 0, "生日快乐，第一个说的"), (U, 1, "你居然卡点！")], "completed"),
    ("e_weather", 10, "08:10", "抱怨天气", "早上她说降温了，出门忘了带外套。", [(U, 0, "好冷忘带外套了")], "removed"),
    ("e_old", 4, "19:30", "想学游泳（旧版）", "她想学游泳。", [(U, 0, "我今年一定要学会游泳")], None),
]
def raw(conn, session: str, role: str, text: str, t: datetime) -> int:
    return conn.execute("INSERT INTO raw_messages (session, role, text, at, ts, source, message_id, extra) "
                        "VALUES (?,?,?,?,?,'weimian','','{}')", (session, role, text, utc(t), t.timestamp())).lastrowid


def build(path: Path) -> Path:
    """建一个演示库：21 条 Scene（含身份入口、归档、过时、里程碑、原话、写重了的）、7 条 Event（各种沉淀状态）、
    整理失败的段、被想起的记录、修改历史。"""
    from weimian_memory.web import actions
    path = Path(path)
    store.init(path)
    usage.init(path)
    with store.transaction(path) as conn:
        for sid, days, title, body, moods, ms, cues, quotes in [PINNED, *SCENES]:
            t = ago(days, "21:00")
            memories.insert_scene(conn, sid, title=title, body=body, date=t.date().isoformat(), moods=moods, cues=cues,
                                  milestone=ms, importance=None, extra={}, actor="assistant",
                                  source_event_id="e_bday_ev" if sid == "s_birthday" else None,
                                  origin="legacy-import" if days > 60 else "write")
            conn.execute("UPDATE memories SET created_at=?, updated_at=? WHERE id=?", (utc(t), utc(t), sid))
            conn.execute("UPDATE revisions SET at=? WHERE memory_id=?", (utc(t), sid))
            for role, said in quotes:
                raw(conn, MAIN, role, said, t - timedelta(minutes=5))
            memories.set_quotes(conn, sid, [{"speaker": r, "text": s} for r, s in quotes], t.date().isoformat())
            memories.reindex(conn, sid)
        conn.execute("UPDATE memories SET pinned=1 WHERE id='s_self'")
        conn.execute("UPDATE memories SET status='archived' WHERE id='s_archived'")
        for eid, days, start, title, body, said, box in EVENTS:
            t0 = ago(days, start)
            lines = [(raw(conn, MAIN, r, s, t0 + timedelta(minutes=m)), r, s, t0 + timedelta(minutes=m)) for r, m, s in said]
            extra = {"source_started_at": utc(t0), "source_ended_at": utc(lines[-1][3])}
            made = utc(t0 + timedelta(hours=9))
            conn.execute("INSERT INTO memories (id, kind, status, title, body, date, importance, revision, origin, extra, "
                         "replaced_by, created_at, updated_at) VALUES (?, 'event', ?, ?,?,?,3,1,'organize',?,?,?,?)",
                         (eid, "superseded" if eid == "e_old" else "active", title, body, t0.date().isoformat(),
                          store.dumps(extra), "e_swim" if eid == "e_old" else None, made, made))
            memories.add_revision(conn, eid, "整理新建", "organize")
            memories.reindex(conn, eid)
            for rid, role, text, t in lines:
                conn.execute("INSERT INTO evidence (id, memory_id, role, text, at, ts, session, message_id, raw_id, active) "
                             "VALUES (?,?,?,?,?,?,?,'',?,1)", (f"ev{rid}", eid, role, text, utc(t), t.timestamp(), MAIN, rid))
            if box:
                conn.execute("INSERT INTO mailbox (event_id, status, scene_id, revision, updated_at) VALUES (?,?,?,1,?)", (eid, box, "s_birthday" if box == "completed" else None,
                                                                      utc(t0 + timedelta(days=1))))
        t0 = ago(9, "21:30")
        talk = [(U, "我今天又在讲道理了吗"), (A, "有一点。我不是不想站你这边"), (U, "那你先抱抱"), (A, "抱抱。然后我们慢慢说"),
                (U, "其实就是被领导说了两句"), (A, "那不是你的错，是他说话太冲")]
        rid = [raw(conn, MAIN, r, s, t0 + timedelta(minutes=2 * i)) for i, (r, s) in enumerate(talk)]
        conn.execute("INSERT INTO organize_segments VALUES (?,?,?,?,?,?,?,'failed','[]',?,3,'zz-claude',?)",
                     (f"{MAIN}:{rid[-1]}", MAIN, rid[0], rid[-1], t0.timestamp(), (t0 + timedelta(minutes=10)).timestamp(),
                      len(talk), "JSON 解析不了（Expecting ',' delimiter，可能输出被截断，写短一些）", utc(ago(8, "04:05"))))
        for i, st in enumerate(["done"] * 9 + ["skipped"] * 2):
            conn.execute("INSERT INTO organize_segments VALUES (?,?,0,0,0,0,3,?,'[]','',1,'zz-claude',?)",
                         (f"{MAIN}:old{i}", MAIN, st, utc(ago(i, "04:05"))))
        conn.execute("INSERT INTO meta VALUES ('job:organize', ?)", (store.dumps(
            {"day": ago(0).date().isoformat(), "status": "ok", "at": utc(ago(0, "04:05")),
             "result": {"segments": 3, "events": 2, "done": 2, "skipped": 1}}),))
        for a, b, s in [("s_noodle", "s_noodle2a", 0.88), ("s_noodle", "s_noodle2b", 0.86), ("s_noodle2a", "s_noodle2b", 0.93),
                        ("s_moon", "s_song", 0.78), ("s_rain", "s_rain2", 0.86)]:
            conn.execute("INSERT INTO duplicate_pairs (a, b, score, status, found_at) VALUES (?,?,?,'open',?)", (a, b, s, utc(ago(1))))
        for mid, kind, n, days in [("s_rain", "recall", 5, 2), ("s_together", "search", 2, 6), ("s_together", "read", 1, 6),
                                   ("s_sleep", "recall", 3, 1), ("s_meet", "recall", 2, 30), ("s_birthday", "read", 1, 15),
                                   ("s_cat", "search", 1, 20), ("s_self", "recall", 9, 0), ("s_fight", "recall", 2, 9)]:
            for i in range(n):
                conn.execute("INSERT INTO hits (memory_id, kind, session, at) VALUES (?,?,?,?)",
                             (mid, kind, MAIN, utc(ago(days + i, "21:00"))))
        memories.link(conn, "s_rain", "s_rain2", "echoes", "都在说那把透明伞", "assistant")
        memories.link(conn, "s_fight", "s_together", "related", "说好有事直接说", "assistant")
        memories.update(conn, "s_letter", {"moods": ["感动", "想哭"]}, reason="补上情绪", actor="assistant")
    trip = next(s for s in SCENES if s[0] == "s_trip")
    actions.edit(path, "s_trip", {"date": ago(46).date().isoformat(), "reason": "日期记错了，是周六说的"})
    actions.edit(path, "s_trip", {"body": trip[3] + "她后来又加了一项：防晒霜。", "reason": "补一句她后来加的"})
    actions.set_status(path, "s_old_plan", {"status": "outdated", "replaced_by": "s_new_plan", "reason": "下雨改成看展了"})
    from weimian_memory import simplify
    simplify.migrate(path)                # 11-22 去掉事件层：旧 Event 迁成待处理的稿，原话复制到 Scene
    return path


def client(tmp: Path, *, organizer=True, names=NAMES):
    """演示库 + create_app（不联网：没有向量/重排/上游模型）。organizer=True 给一个不会被调用的假模型（重试按钮能点）。"""
    from fastapi.testclient import TestClient
    from weimian_memory.app import create_app
    from weimian_memory.config import Settings
    from weimian_memory.llm import FakeLLM
    from weimian_memory.tools import MemoryTools
    settings = Settings(api_token=TOKEN, data_dir=tmp, models_file=tmp / "none.json")
    build(settings.database)
    tools = MemoryTools(settings.database, None, None, fill_on_write=False)
    app = create_app(settings, models={}, tools=tools, fill_every=0, organizer=FakeLLM() if organizer else None,
                     names=names)
    return TestClient(app), settings.database


PAGES = ["/memory/", "/memory/?q=%E9%9B%A8", "/memory/?mood=%E5%BF%83%E5%8A%A8", "/memory/?status=all",
         "/memory/m/s_together", "/memory/m/s_old_plan", "/memory/m/s_self", "/memory/m/e_parcel", "/memory/m/s_trip",
         "/memory/m/s_trip/edit", "/memory/m/s_noodle/edit", "/memory/m/s_trip/history", "/memory/timeline",
         "/memory/drafts", "/memory/drafts?tab=done", "/memory/drafts?tab=rejected",
         "/memory/organize", "/memory/duplicates", "/memory/unused",
         "/memory/m/nope", "/memory/api/memories?status=active&limit=8&q=%E7%9C%8B%E5%B1%95",
         "/memory/api/memories?status=active&limit=8&q=%E5%B1%95", "/memory/api/organize"]


def dump(out: Path) -> None:
    import os
    import tempfile
    os.environ.setdefault("WEIMIAN_MAIN_SESSIONS", MAIN)     # 页面上显示"主聊天"（和线上配了主私聊一样）
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        c, db = client(Path(tmp))
        auth = {"Authorization": f"Bearer {TOKEN}"}
        with c:
            month = c.get("/memory/api/timeline", headers=auth).json()
            pages = PAGES + ([f"/memory/timeline?month={month['prev']}"] if month.get("prev") else [])
            manifest = {}
            for i, url in enumerate(pages):
                r = c.get(url, headers=auth)
                name = f"p{i:02d}" + (".json" if "/api/" in url else ".html")
                (out / name).write_bytes(r.content)
                manifest[url] = {"file": name, "status": r.status_code, "type": r.headers["content-type"]}
            for asset in ("page.css", "page.js"):
                r = c.get("/memory/assets/" + asset, headers=auth)
                (out / asset).write_bytes(r.content)
                manifest["/memory/assets/" + asset] = {"file": asset, "status": 200, "type": r.headers["content-type"]}
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    print(json.dumps({u: m["status"] for u, m in manifest.items()}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    dump(Path(sys.argv[1]))
